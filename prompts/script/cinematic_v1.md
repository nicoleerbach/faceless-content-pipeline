Write a cinematic micro-story for a faceless short.

Niche: {{niche_name}}
Tone: {{tone}}
Topic title: {{topic_title}}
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
      "role": "setup",
      "text": "3 to 8 words",
      "claim": "factual sentence supported by a source",
      "source_ids": ["..."],
      "visual_query": "short search phrase",
      "visual_prompt": "full cinematic shot prompt using the art direction",
      "shot_kind": "object"
    }
  ],
  "description": "...",
  "hashtags": ["..."]
}

Story shape, in order:
1. setup: mundane opening
2. question: someone asks why
3. epiphany: the mechanism becomes clear
4. resolution: the everyday object makes sense
5. optional title_card: one red-card line
6. loop: punchy closing line that can replay into the opening

Rules:
- 10 to 12 beats. One spoken line per shot.
- Each spoken line is 3 to 8 words.
- Keep visual_prompt consistent with the art direction across every shot.
- shot_kind is one of: object, wireframe, portrait, wide, motion_graphic, title_card.
- Every factual beat cites source_ids. Do not invent facts.
- The last spoken line must echo the opening so the Short can loop.
- No medical, legal, or personalized financial advice.
