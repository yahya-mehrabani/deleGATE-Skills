# Skill Portability & Evaluation Guide

## Packaging Check
Validate skill structure and frontmatter using `skill-creator`:
```bash
python3 /root/.agents/skills/skill-creator/scripts/quick_validate.py .agents/skills/delegate
```

## Smoke & Compatibility Test
Run the portable stdlib-only smoke suite in any target host's shell:
```bash
python3 .agents/skills/delegate/scripts/selftest.py
```

## Behavioral Evals (`evals/`)
`evals/` contains prompt test cases structured per `skill-creator/references/schemas.md` (`prompt.md`, `case.yaml`, `graders/`). These directories are automatically excluded if packaged into a `.skill` bundle.
