# Secrets and free defaults

The pipeline is designed to run end to end with **no paid accounts**. Dry-run
needs no secrets. Live YouTube posting needs an LLM key plus YouTube OAuth.

Never commit secret values. Local runs read `.env`. GitHub Actions reads
repository secrets with the same names.

## Free defaults (no account required)

| Capability | Default | Notes |
|---|---|---|
| Voice | `edge-tts` | Neural Microsoft Edge voices. No API key. Needs network. |
| Visuals | B-roll library, then procedural clips | Pexels/Pixabay used when their free API keys exist. |
| Music | Procedural bed | Replace later with a licensed catalog if you want. |
| Research/script in dry-run | Seed topics + mock composer | Live ranking/scripting needs `LLM_API_KEY`. |
| Publish in dry-run | Local receipt only | No upload. |

## Optional free keys

| Secret | Used for |
|---|---|
| `PEXELS_API_KEY` | Free stock video from Pexels |
| `PIXABAY_API_KEY` | Free stock video from Pixabay |
| `YOUTUBE_API_KEY` | Optional YouTube search during research |

## Required for live posting

| Secret | Used for |
|---|---|
| `LLM_API_KEY` | Research ranking and script writing |
| `LLM_BASE_URL` | Optional. Defaults to `https://api.openai.com/v1` |
| `LLM_MODEL` | Optional. Defaults to `gpt-4o-mini` |
| `YOUTUBE_CLIENT_ID` | YouTube Data API OAuth client |
| `YOUTUBE_CLIENT_SECRET` | YouTube Data API OAuth client |
| `YOUTUBE_REFRESH_TOKEN` | Long-lived upload token for the channel |
| `YOUTUBE_FORGED_STORY_CLIENT_ID` | Optional prefixed Forged Story client id |
| `YOUTUBE_FORGED_STORY_CLIENT_SECRET` | Optional prefixed Forged Story client secret |
| `YOUTUBE_FORGED_STORY_REFRESH_TOKEN` | Optional prefixed Forged Story refresh token |
| `REVIEW_AGE_RECIPIENT` | age public recipient for the encrypted review packet. Secret or Actions variable. |

Prefixed secrets win when present. Forged Story falls back to the unprefixed `YOUTUBE_*` names. Other channels use only their own prefix.

## Optional paid adapters

| Secret | Used for |
|---|---|
| `ELEVENLABS_API_KEY` | Only if a voice in `configs/voices.yaml` sets `provider: elevenlabs` |
| `XAI_API_KEY` | Primary cinematic visuals: Grok Imagine lite 720p image-to-video plus stills, and xAI dramatic TTS |
| `HIGGSFIELD_KEY_ID` | Higgsfield API key id. Style packs (Forged Story) make their cutout stills with it, and the optional video upgrade uses it too |
| `HIGGSFIELD_KEY_SECRET` | Higgsfield API key secret, paired with the key id |
| `HIGGSFIELD_API_KEY` | Instead of the two above: the key as `KEY_ID:KEY_SECRET` in one secret |
| `HIGGSFIELD_BASE_URL` | Higgsfield API base URL |
| `HIGGSFIELD_VIDEO_MODEL` | Optional model path, default Wan 3.0 text-to-video |

## Rough cinematic cost per 26s video

The default per-video cap is $1.50.

| Secret | Used for | Rough cost per video |
|---|---|---|
| `XAI_API_KEY` | Grok Imagine lite 720p image-to-video and stills | About $0.80-$1.20 |
| `XAI_API_KEY` | xAI dramatic TTS | Under $0.01 |
| `HIGGSFIELD_KEY_ID` + `HIGGSFIELD_KEY_SECRET` | Style pack stills, Muse Image 2.0 at $0.01 each | About $0.10-$0.12 (10-12 stills) |
| `HIGGSFIELD_API_KEY` | Optional Higgsfield video upgrade | About $1.50-$2.50, still limited by the $1.50 cap unless the cap is raised |
| `ELEVENLABS_API_KEY` | Optional dramatic voice | About $0.03-$0.05 |
| `LLM_API_KEY` | Live research and scripts | A few cents |

## GitHub Actions

Add the secrets under **Settings → Secrets and variables → Actions**. Until
`LLM_API_KEY` and the three YouTube OAuth secrets exist, the daily workflow
runs with `--dry-run`.

The B-roll library and `runs/history.jsonl` are restored and saved with the
Actions cache. Cache eviction is possible; object storage is on the roadmap
for durable library persistence.

The daily workflow does not upload rendered media, scripts, or run folders.
Artifact upload is opt-in with `upload_summaries`. When enabled, it uploads
only a status and cost JSON. Logs redact secret values and bearer tokens.

## YouTube refresh token

1. Create a Google Cloud project and enable YouTube Data API v3.
2. Create an OAuth desktop client.
3. Run a one-time local consent flow with scope
   `https://www.googleapis.com/auth/youtube.upload`.
4. Store the refresh token as `YOUTUBE_REFRESH_TOKEN`.

The publisher refreshes an access token on each live upload. Tokens never
belong in `configs/platforms.yaml`.

## Higgsfield API key for style pack stills

The Higgsfield API bills a prepaid dollar balance that is separate from a
Higgsfield web plan's credits; plan credits can't be moved to it.

1. Sign in at console.higgsfield.ai with the Higgsfield account.
2. Add funds to the API balance (the minimum top-up is $5, about 500 stills).
3. Create an API key. It shows a key id and a secret once.
4. In GitHub, Settings > Secrets and variables > Actions, add
   `HIGGSFIELD_KEY_ID` and `HIGGSFIELD_KEY_SECRET`.

Without the key, a style pack run falls back to the b-roll library and then to
drawn stand-ins, so the video still renders but with placeholder pictures.
