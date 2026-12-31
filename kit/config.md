# Configuration

> Edit this file with your personal details. Every skill reads this file.

---

## Personal Info

- **Name:** [Your Full Name]
- **Degree suffix:** [e.g., Ph.D., M.S., or leave blank]
- **Email:** [your@email.com]
- **Phone:** [+1 XXXXXXXXXX]
- **Location:** [City, State ZIP]
- **LinkedIn:** [URL or leave blank]
- **Google Scholar:** [URL or leave blank]
- **ORCID:** [URL or leave blank]
- **Website:** [URL or leave blank]

---

## Document Preferences

- **Resume pages:** the number in profile.yaml (one, unless you change it)
- **CV pages:** 5
- **Resume bullet variant:** 1L or 2L (a bullet fills one whole line or two)
- **CV bullet variant:** 2L/3L mix
- **Skills config (resume):** 3 to 5 groups, one line each
- **Skills config (CV):** 4-4-3-3-3 (17 lines, 5 groups)
- **Immigration line:** only what profile.yaml says, and only when the posting asks about work authorization
- **Cover letter length (with resume):** one page, usually 250-300 words. Going to 400 is acceptable for a story worth the room

### When a file gives another number

The skills and reference files were written for a two-page resume. Where one of their limits differs from this section, this section is the limit. No check is skipped because of that.

---

## Provenance Flags

Track the publication status of your work. Skills check this table before every output.

| Item | Status | Correct Framing |
|------|--------|----------------|
| _Example: My Nature paper_ | _under review_ | _"under review at Nature" — never say "published in Nature"_ |
| _Example: Internal tool_ | _unpublished_ | _"infrastructure I developed" — never imply peer-reviewed_ |

Add your own rows. Delete the examples.

---

## KB Corrections Log

Verified errors to never re-introduce. Add entries as you catch mistakes.

| Correction | Details |
|-----------|---------|
| _Example: Tool X name_ | _It's "ToolX-v2" not "ToolX". Always use the correct name._ |

---

## Role Types

Define the role types you're targeting. Each gets a bundle during setup.

| Role Name | Target Employers | Tier | Bundle File |
|-----------|-----------------|------|-------------|
| _Example: National Lab_ | _DOE labs, national facilities_ | _1_ | _bundle_national_lab.md_ |
| _Example: Industry R&D_ | _Tech companies, R&D divisions_ | _2_ | _bundle_industry_rd.md_ |

**Tier guide:** 1 = strongest evidence, full portfolio | 2 = strong with targeted emphasis | 3 = viable with careful framing

---

## Role-Type Decision Tree

Customize this to map JD keywords to your role types.

| If JD mentions... | Primary profile | Secondary (hybrid) |
|-------------------|----------------|-------------------|
| _[your domain keywords]_ | _[role type]_ | _[secondary or --]_ |

---

## FIXED Sections

List template sections that should NEVER be modified during generation.
These are copied verbatim from your template every time.

- Education
- Publications (CV)
- Honors & Awards
- Header block (name, contact, links)
- _[Add any other fixed sections]_

---

## Output Rules

- **Email in all outputs:** [same as Personal Info email]
- **Resume package:** [N] pages + 1-page cover letter
- **CV package:** [N] pages + 1-2 page cover letter
- **Deliver both files:** the .tex source and its PDF
