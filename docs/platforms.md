# Platform specs

This file is generated from `configs/platforms_specs.yaml`.
Edit the YAML, then run:

```bash
python -m faceless_pipeline.tools.render_platform_docs
```

Stages that care about length, aspect ratio, caption limits, monetization,
or posting windows load the YAML. This Markdown copy is for humans.

## YouTube Shorts (`youtube_shorts`)

- Status: `active`
- Frame: 1080x1920 (9:16) at 30 fps
- Length: 15-60s (preferred 45s)
- Codecs: h264 / aac in `mp4`
- Title limit: 100 characters
- Description limit: 5000 characters
- Caption line limit: 100 characters
- Hashtag limit: 15
- Burned captions: yes
- Posting windows (America/New_York): 11:00, 15:00, 19:00
- Publisher adapter: `youtube_data_api`

### Monetization notes

Shorts can earn through the YouTube Partner Program Shorts revenue share once eligibility is met. Retention and a strong first three seconds matter more than raw length. YouTube's inauthentic-content rules reject mass-produced, template-like, repetitive AI videos at the channel level, so each Short needs a sourced claim, a novel script, and varied visuals. Disclose realistic synthetic or altered visuals on upload when required.

### Content notes

Hook in the first 1-3 seconds. Spoken language, short sentences, one idea. End with a clear CTA (follow, comment, or watch next). Keep on-screen text inside safe margins so UI chrome does not cover captions.

## TikTok (`tiktok`)

- Status: `planned`
- Frame: 1080x1920 (9:16) at 30 fps
- Length: 10-60s (preferred 34s)
- Codecs: h264 / aac in `mp4`
- Title limit: 150 characters
- Description limit: 2200 characters
- Caption line limit: 150 characters
- Hashtag limit: 8
- Burned captions: yes
- Posting windows (America/New_York): 09:00, 12:00, 19:00
- Publisher adapter: `tiktok_content_posting`

### Monetization notes

Creativity Program eligibility depends on region, follower count, and video length. Prefer original audio and visuals. Trend-aware pacing and a hook in the first 1-2 seconds typically outperform slower openings.

### Content notes

High energy, native vertical framing, on-screen text that reads without sound. Keep captions short. TikTok publishing is not wired yet; adding it should require a publisher adapter plus this spec, not a pipeline rewrite.
