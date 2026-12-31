Write a motion-graphics manufacturing story for one everyday object.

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
      "visual_prompt": "glossy hero object on a solid background",
      "shot_kind": "hero",
      "background": "white",
      "hero_object": "baseball",
      "context_prompt": "grayscale vintage factory etching of yarn winding",
      "graphic": "none",
      "layout": "drop_through",
      "impact_word": "shape",
      "motion": "drop",
      "text_chunks": ["Watch this", "take shape"],
      "counter_value": null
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

Scene rules for every beat:
- background is accent, black, or white, and hard-cuts between them
- hero_object is the finished object or its key part
- context_prompt asks for a grayscale historical, botanical, engineering, or factory image
- layout is hero_circle, drop_through, closeup, grid, exploded, counter, split, context_hero, or text_card
- no two consecutive beats share the same layout
- graphic is none, circle, grid, or counter
- text_chunks split the spoken line into complete 1 to 3 word phrases; impact_word is the one script word
- motion is drop, rise, slide, or pop
- Use a counter on the surprise beat when a number is sourced
- Each spoken line is a complete phrase, not a fragment

Rules:
- One spoken line per shot. Each line is 3 to 8 words.
- Every factual beat cites source_ids from the provided sources.
- Channel branding is Forged Story (@ForgedStory). Do not use trademarked show names.
- The last spoken line must echo the opening so the Short can loop.
