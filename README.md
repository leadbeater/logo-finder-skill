# logo-finder-skill

A logo finder skill for Claude and other AI agents that sources company logos to a human standard and inserts them into documents gracefully. Built on the open [Agent Skills](https://agentskills.io) standard.

We've all been there. You're prepping a deck and need a logo garden, but what your agent delivered is half-baked. Logos on white rectangles when you need transparent PNGs, the wrong size, the wrong corporate entity. No more logo drama, friend!

This skill teaches your agent to source logos the way a careful human does — taught by someone who has worked in advertising agencies and startups for nearly two decades and made more logo slides than she can count.

## What it does

- **Confirms the right corporate entity.** "Mercury" is a bank, an insurer, and a marine-engine maker. The skill anchors on the official website domain, checks your own context (documents, CRM) first, and asks when it's genuinely ambiguous.
- **Checks accuracy against the company's own site.** The internet is full of pre-rebrand logos. Whatever the source, the candidate gets compared to what the company uses today.
- **Verifies instead of trusting.** A bundled script checks that a "transparent PNG" is actually transparent, that resolution is high enough for a slide, and how much padding is hiding in the file.
- **Handles mark formats.** Lockup, wordmark, or square icon — it asks or infers from where the logo is going, instead of mixing a bare icon with a full lockup on the same slide.
- **Normalizes by visual weight, not pixel size.** Files ship with wildly different padding, and a wide wordmark at the same height as a square icon looks huge. The script trims to actual logo content and equalizes by content area, so a row of logos just looks right.
- **Converts when the official variant doesn't exist.** Full color → black, white (reverse), grayscale, or any single color, keeping the transparency silhouette, with a warning when a logo's internal contrast means the conversion needs a human look.
- **Keeps a human in the loop.** Before anything ships, you get a contact sheet showing every logo on light and dark backgrounds with quality flags. You approve; the agent doesn't guess.
- **Builds a library as it goes.** Sourced logos are saved to a `logo-library/` folder and reused, so each brand costs effort once.

## Install

**Claude Code (terminal or desktop app):** grab the code (`git clone https://github.com/leadbeater/logo-finder-skill` or **Code → Download ZIP** on this page) and copy the folder to `~/.claude/skills/logo-finder/`. That's it — no registration step.

**Claude app / Cowork:** package the folder as a `.skill` file (zip it) or have Claude do it, then save it to your account.

**Other agents:** this follows the [Agent Skills](https://agentskills.io) open standard — a `SKILL.md` with YAML frontmatter plus a `scripts/` folder. Any compliant agent can use it. The script needs Python 3 with Pillow (`pip install pillow`); SVG rasterization uses ImageMagick or cairosvg if available.

## Use

Ask naturally:

> Add logos for our three new customers to the town hall deck — full color, sized consistently.

> I need the Vercel logo in white for a dark slide.

> Get me square icons for these eight companies for a comparison table.

## A note on logos and copyright

This skill retrieves publicly available brand assets. All logos and trademarks belong to their owners. It's built for internal reference use — decks, internal docs, that kind of thing. Not your billboard in Times Square. Using someone's logo externally or commercially generally requires their permission — that responsibility sits with you. This isn't legal advice.

---

Built by Kate Leadbeater, with Claude.
