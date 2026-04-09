import os
import re
import subprocess


CODE_SEARCH_TIMEOUT = 3
CODE_SEARCH_MAX_HITS = 6
CODE_SEARCH_MAX_OUTPUT = 2400
PROJECT_ROOT = os.getenv("OPS_ASSISTANT_PROJECT_ROOT", os.path.dirname(__file__))


def extract_search_terms(user_text: str) -> list:
    text = user_text or ""
    candidates = set()

    patterns = [
        r"`([^`]{2,80})`",
        r"'([^']{2,80})'",
        r'"([^"]{2,80})"',
        r"\b[A-Za-z_][A-Za-z0-9_./:-]{2,80}\b",
    ]
    for pattern in patterns:
        for match in re.findall(pattern, text):
            candidate = match.strip()
            if not candidate:
                continue
            if candidate.lower() in {"http", "https", "error", "model"}:
                continue
            candidates.add(candidate)

    if "internal error" in text.lower():
        candidates.add("internal error")
    if "500" in text:
        candidates.add("500")

    ranked = sorted(candidates, key=lambda item: (-len(item), item))
    return ranked[:6]


def search_local_code(user_text: str, log_debug=None) -> str:
    terms = extract_search_terms(user_text)
    if not terms:
        return ""

    snippets = []
    for term in terms:
        cmd = [
            "rg",
            "-n",
            "--no-heading",
            "--smart-case",
            "--glob",
            "!__pycache__/**",
            "--glob",
            "!.git/**",
            term,
            PROJECT_ROOT,
        ]
        try:
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=CODE_SEARCH_TIMEOUT,
                check=False,
            )
        except Exception as e:
            if log_debug:
                log_debug("CODE", f"search failed for term={term!r}: {e}")
            continue

        output = (result.stdout or "").strip()
        if not output:
            continue

        lines = output.splitlines()[:CODE_SEARCH_MAX_HITS]
        snippets.append(f"[term={term}]\n" + "\n".join(lines))
        if len("\n\n".join(snippets)) >= CODE_SEARCH_MAX_OUTPUT:
            break

    merged = "\n\n".join(snippets).strip()
    return merged[:CODE_SEARCH_MAX_OUTPUT]
