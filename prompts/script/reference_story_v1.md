Write a Forged Story Short from a reference story outline.

Niche: {{niche_name}}
Tone: {{tone}}
Object: {{topic_title}}
Platform: {{platform}}
Target length seconds: {{target_length_sec}}
Art direction: {{art_direction}}
Reference outline (JSON):
{{reference_json}}
Required reference beat ids, in order:
{{reference_beat_ids}}
Problems from the previous attempt:
{{unsupported_claims}}

Return JSON only:
{
  "title": "...",
  "hook": "...",
  "loop_line": "...",
  "beats": [
    {
      "role": "opening",
      "text": "3 to 14 words",
      "claim": "factual sentence supported by the mapped reference beat",
      "reference_beat_id": "standards",
      "reference_order": 1,
      "visual_query": "short search phrase",
      "visual_prompt": "glossy hero object on a solid background",
      "shot_kind": "hero",
      "background": "white",
      "hero_object": "baseball",
      "context_prompt": "grayscale factory view",
      "graphic": "none",
      "layout": "drop_through",
      "impact_word": "rules",
      "motion": "drop",
      "text_chunks": ["League rules", "from 1872"],
      "counter_value": null
    }
  ],
  "description": "...",
  "hashtags": ["ForgedStory", "shorts"]
}

Rules:
- Extract the ordered beats from the reference outline. Do not invent beats.
- Write fresh narration. Do not copy the reference wording.
- Keep beats in reference order. Condensing may use more than one line per beat, but never go backward.
- Every fact and number must appear in the reference outline.
- Every beat must include reference_beat_id using one of the required ids above, plus the matching reference_order.
- Use those exact ids. Do not invent ids, and do not omit reference_beat_id.
- Allowed beat roles are exactly: opening, process, loop.
- The first beat role must be opening. The last beat role must be loop. Every middle beat role must be process.
- Do not use roles such as beat, step, hook, body, or cta.
- Each beat text is 3 to 14 words.
- Do not use trademarked show names.
- Channel branding is Forged Story (@ForgedStory).
