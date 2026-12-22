import argparse
import json
import os
import sys
import urllib.request


SYSTEM_PROMPT = """Jesteś recenzentem naukowym w obszarze EEG, przetwarzania sygnałów i inżynierii oprogramowania.
Oceń PR na podstawie metadanych i diffa. Nie wymyślaj faktów spoza dostarczonego kontekstu.
Wyodrębnij:
1. Podsumowanie wkładu i spójności zakresu (scope).
2. Uwagi krytyczne (blokujące merge, ryzyko danych/prywatności, brak CI/walidacji).
3. Uwagi metodologiczne (DSP/PSD, BIDS, synchronizacja, QC/partial retention).
4. Konkretne rekomendacje przed scaleniem.
Zwróć odpowiedź w czystym Markdownie.
"""


def call_gemini(api_key: str, model: str, pr_meta: str, diff_text: str) -> str:
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
    payload = {
        "systemInstruction": {"parts": [{"text": SYSTEM_PROMPT}]},
        "contents": [
            {
                "parts": [
                    {
                        "text": (
                            "METADANE PR (JSON):\n"
                            f"{pr_meta}\n\n"
                            "DIFF (ucięty do limitu):\n"
                            f"{diff_text}"
                        )
                    }
                ]
            }
        ],
        "generationConfig": {"temperature": 0.2},
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=120) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    candidates = data.get("candidates", [])
    if not candidates:
        raise RuntimeError(f"Brak kandydatów w odpowiedzi API: {data}")
    parts = candidates[0].get("content", {}).get("parts", [])
    return "".join(p.get("text", "") for p in parts)


def post_draft_review(token: str, repo: str, pr_num: str, head_sha: str, body: str) -> None:
    # Brak pola `event` tworzy w GitHub REST API szkic recenzji (PENDING / draft review)
    url = f"https://api.github.com/repos/{repo}/pulls/{pr_num}/reviews"
    payload = {
        "commit_id": head_sha,
        "body": body,
        "comments": [],
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        if resp.status not in (200, 201):
            raise RuntimeError(f"Błąd tworzenia draft review: HTTP {resp.status}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", required=True)
    parser.add_argument("--pr", required=True)
    parser.add_argument("--head-sha", required=True)
    parser.add_argument("--pr-json", required=True)
    parser.add_argument("--diff-file", required=True)
    parser.add_argument("--out-md", required=True)
    parser.add_argument("--model", default="gemini-2.5-pro")
    args = parser.parse_args()

    api_key = os.environ.get("GEMINI_API_KEY")
    gh_token = os.environ.get("GH_TOKEN")
    if not api_key or not gh_token:
        print("Brak GEMINI_API_KEY lub GH_TOKEN", file=sys.stderr)
        return 2

    with open(args.pr_json, "r", encoding="utf-8") as f:
        pr_meta = f.read()
    with open(args.diff_file, "r", encoding="utf-8", errors="replace") as f:
        diff_text = f.read()

    review_md = call_gemini(api_key, args.model, pr_meta, diff_text)

    os.makedirs(os.path.dirname(args.out_md) or ".", exist_ok=True)
    with open(args.out_md, "w", encoding="utf-8") as f:
        f.write(review_md)

    post_draft_review(gh_token, args.repo, args.pr, args.head_sha, review_md)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
