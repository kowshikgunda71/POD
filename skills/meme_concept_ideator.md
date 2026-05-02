---
name: meme_concept_ideator
description: Generate law-humor visual concept ideas using meme template patterns and Pillow-compatible layout specs
version: 1.0.0
roles: [design_brief_normalizer, research_coordinator]
source_skill: creative/meme-generation
---

# Meme Concept Ideator Skill

## Purpose

Generate print-on-demand design concepts grounded in recognizable meme structures.
Law-humor products work best when they use a familiar visual format the buyer
instantly recognizes, so the joke lands without needing explanation.

## Meme Template Library (Law-Humor Edition)

### Template: "Objection Overruled"
- Layout: two-panel. Top: setup text. Bottom: punchline text.
- Works on: mug wrap, tote bag, poster.
- Safe for Etsy: yes (generic courtroom language, no real case citations).

### Template: "Drake Approving / Disapproving"
- Layout: left column (thumbs down label), right column (thumbs up label).
- Works on: poster, framed print.
- IP Risk: HIGH — Drake likeness is copyrighted. Do NOT use actual image.
  Use abstract silhouette or text-only version instead.

### Template: "Expanding Brain"
- Layout: 4-panel escalating absurdity.
- Works on: poster, canvas, notebook.
- Safe for Etsy: yes (no protected likeness).

### Template: "One Does Not Simply"
- Layout: image + bold bottom text.
- IP Risk: MEDIUM — Boromir character is Warner Bros. Use text-only version.

### Template: "This Is Fine (Dog)"
- Layout: character in burning room.
- IP Risk: HIGH — KC Green copyright. Text-only adaptation only.

### Template: "Text-Only Impact Font"
- Layout: white bold text, black outline, on solid background.
- Works on: mug, tshirt, poster, sticker.
- Safe for Etsy: yes — safest option, no likeness issues.

## Design Spec Output

When generating a meme-inspired design brief, always output:

```json
{
  "template_name": "string",
  "layout_type": "two_panel|four_panel|text_only|single_image",
  "top_text": "string",
  "bottom_text": "string",
  "font_style": "impact|montserrat|playfair",
  "background_color": "#hex",
  "text_color": "#hex",
  "ip_risk": "low|medium|high",
  "ip_rationale": "string",
  "pillow_compatible": true
}
```

## Rules

- Never use a protected character likeness directly — text-only adaptations only.
- Always set `ip_risk` before returning.
- If template involves a character, escalate to `security_sentinel` for IP check.
- Pillow-compatible means: all elements are text and solid shapes, no raster image required.
