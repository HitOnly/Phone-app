// Research calls. The phone talks to the Gemini API directly with the key the
// user saved in Settings; nothing passes through any server of ours.

import { buildPrompt, normalizeUrl, parseResearch } from "./core.js";

const API = "https://generativelanguage.googleapis.com/v1beta";
export const DEFAULT_MODEL = "gemini-flash-latest";

async function call(path, key, options = {}) {
  const response = await fetch(`${API}/${path}`, {
    ...options,
    headers: { "x-goog-api-key": key, "content-type": "application/json", ...(options.headers || {}) },
  });
  let payload = null;
  try {
    payload = await response.json();
  } catch {
    /* non-JSON error body */
  }
  if (!response.ok) {
    const message = payload?.error?.message || `Gemini returned HTTP ${response.status}`;
    const error = new Error(message);
    error.status = response.status;
    throw error;
  }
  return payload;
}

// Models this key can use for research, newest-looking first.
export async function listModels(key) {
  const payload = await call("models?pageSize=200", key);
  return (payload.models || [])
    .filter((m) => (m.supportedGenerationMethods || []).includes("generateContent"))
    .map((m) => m.name.replace(/^models\//, ""))
    .filter((name) => /^gemini/.test(name) && !/(embedding|image|tts|audio|live|robotics|computer)/.test(name))
    .sort((a, b) => b.localeCompare(a, undefined, { numeric: true }));
}

// YouTube's public oEmbed gives the title and channel without a key. Optional.
export async function fetchVideoInfo(videoId) {
  try {
    const response = await fetch(
      `https://www.youtube.com/oembed?format=json&url=${encodeURIComponent(normalizeUrl(videoId))}`,
    );
    if (!response.ok) return {};
    const data = await response.json();
    return { title: data.title || "", channel: data.author_name || "" };
  } catch {
    return {};
  }
}

function readAnswer(payload) {
  const candidate = payload?.candidates?.[0];
  const text = (candidate?.content?.parts || []).map((part) => part.text || "").join("");
  const chunks = candidate?.groundingMetadata?.groundingChunks || [];
  const sources = [];
  for (const chunk of chunks) {
    const uri = chunk.web?.uri;
    if (uri && !sources.some((s) => s.url === uri)) sources.push({ url: uri, title: chunk.web.title || "" });
  }
  if (!text) {
    const reason = payload?.promptFeedback?.blockReason || candidate?.finishReason || "no answer";
    throw new Error(`Gemini gave no answer (${reason}).`);
  }
  return { text, sources };
}

// Research one video. First attempt lets the model watch the video and search
// the web; if the API rejects that (long video, unsupported model), fall back
// to web search with the title only.
export async function researchVideo(videoId, { key, model = DEFAULT_MODEL }) {
  const info = await fetchVideoInfo(videoId);
  const prompt = buildPrompt(videoId, { withJson: true, ...info });
  const tools = [{ google_search: {} }];
  const attempts = [
    {
      contents: [{ role: "user", parts: [{ file_data: { file_uri: normalizeUrl(videoId) } }, { text: prompt }] }],
      tools,
      generationConfig: { temperature: 0.2, mediaResolution: "MEDIA_RESOLUTION_LOW" },
    },
    {
      contents: [{ role: "user", parts: [{ text: prompt }] }],
      tools,
      generationConfig: { temperature: 0.2 },
    },
  ];
  let lastError;
  for (const body of attempts) {
    try {
      const payload = await call(`models/${encodeURIComponent(model)}:generateContent`, key, {
        method: "POST",
        body: JSON.stringify(body),
      });
      const { text, sources } = readAnswer(payload);
      return { text, sources, research: parseResearch(text), info };
    } catch (error) {
      lastError = error;
      // Bad key, no quota, or unknown model: a second attempt cannot help.
      if ([401, 403, 404, 429].includes(error.status)) break;
    }
  }
  throw lastError;
}
