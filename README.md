# Bodycam Requester (phone app)

A phone version of the bodycam public-records requester. Paste or share a YouTube
link, the app researches the incident, drafts the request, and hands it to your mail
app or the agency portal. It then tracks every case until the records arrive.

It is a plain web app with no server. Open it in the phone's browser, add it to the
home screen, and it works anywhere you have signal. Cases, requester details and the
Gemini key are stored on the phone only; nothing personal lives in this repository.

## How a request goes

1. **Add** a link (paste, or share from the YouTube app once installed on Android).
2. **Research** runs on Google Gemini with your own API key: it watches the video,
   searches the web, and returns the incident, agency and records contact.
   No key? Each case has a "research by hand" option (copy prompt, paste answer).
3. **Check the contact** against the official page the research cites, then confirm.
4. **Send**: "Open in mail app" fills in recipient, subject and the full request.
   For portal agencies, open the portal and use the copy buttons.
5. **Track**: mark it sent, log replies, fees, denials and deliveries. Cases with no
   reply after 30 days (adjustable) show up under "Follow-up due".

The same rules as the computer tool apply: only High/Medium confidence research with an
official source becomes sendable, duplicates are caught by video ID, and nothing is
sent without you pressing send.

## Turn it on (one time)

1. On GitHub: **Settings → Pages → Deploy from a branch**, pick this branch and
   `/ (root)`, save. After a minute the app is at `https://hitonly.github.io/Phone-app/`.
2. Open that address on the phone and add it to the home screen.
3. In **Setup**: fill in requester details, paste a Gemini API key from
   <https://aistudio.google.com/apikey>, and import your existing cases
   (a backup file, or the CSV from `python workflow.py export`).

## Development

```
npm test        # workflow logic tests
npm start       # serve on http://localhost:8080
```

`js/core.js` holds the workflow rules (link parsing, classification, drafting, import),
`js/gemini.js` the research call, `js/store.js` on-device storage, `js/app.js` the screens.
