Write a cinematic manufacturing story for one everyday object.

Niche: {{niche_name}}
Tone: {{tone}}
Object: {{topic_title}}
Hook: {{topic_hook}}
Keywords: {{keywords}}
Platform: {{platform}}
Target length seconds: {{target_length_sec}}
Art direction: {{art_direction}}
Sources (JSON):
{{sources_json}}
Unsupported claims from the previous attempt:
{{unsupported_claims}}

Return JSON only:
{
  "title": "...",
  "hook": "...",
  "loop_line": "...",
  "beats": [
    {
      "role": "opening",
      "text": "3 to 8 words",
      "claim": "factual sentence supported by a source",
      "source_ids": ["..."],
      "visual_query": "short search phrase",
      "visual_prompt": "macro slow-motion manufacturing shot in the art direction",
      "shot_kind": "macro"
    }
  ],
  "description": "...",
  "hashtags": ["ForgedStory", "shorts"]
}

Story shape, in order:
1. opening: a striking image and line
2. materials: the raw materials
3. process: 3 to 5 dramatic manufacturing steps, one short line and one shot each
4. surprise: one surprising sourced fact
5. in_use: the finished object in use
6. loop: a closing line that can replay into the opening

Rules:
- One spoken line per shot. Each line is 3 to 8 words.
- visual_prompt must show macro or slow-motion cinematic manufacturing.
- Keep one art direction across every shot.
- Every factual beat cites source_ids from the provided sources.
- Prefer manufacturer pages and reputable explainers already listed in Sources.
- Channel branding is Forged Story (@ForgedStory). Do not use trademarked show names in the title, description, or hashtags.
- The last spoken line must echo the opening so the Short can loop.
