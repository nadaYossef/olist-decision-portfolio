"""Public-review text selection and reproducible annotation sampling."""
from pathlib import Path
import re
import unicodedata
import zipfile
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
THEMES = ["late_delivery", "never_arrived", "wrong_item", "defective",
          "description_mismatch", "praise"]
CODE = dict(zip("LNWDM P".replace(" ", ""), THEMES))

# Patterns intentionally predict explicit wording. The annotation file uses human
# interpretation of the review, including facts hidden from these patterns.
PATTERNS = {
    "late_delivery": r"\batras\w*|fora do prazo|(?:apos|depois d[oae]) (?:o )?prazo|demor\w+ (?:a|para) (?:chegar|entregar)|entrega demor",
    "never_arrived": r"\bnao (?:receb[ia]|chegou|foi entregu[ea]|entregaram)|nem recebi|nunca (?:chegou|recebi)|ainda (?:nao|sem) (?:receb\w*|cheg\w*)",
    "wrong_item": r"(?:produto|item|pedido|cor|tamanho|modelo) errad|(?:veio|recebi|enviaram|mandaram) (?:um )?outro (?:produto|modelo)|(?:cor|tamanho|modelo) diferent",
    "defective": r"\bdefeit\w*|\bquebrad\w*|\bdanificad\w*|\bavariad\w*|\briscad\w*|nao funcion\w*|parou de funcion",
    "description_mismatch": r"diferente d[oae] (?:que (?:foi )?anunciad|anuncio|descricao|foto|imagem)|nao (?:e |era )?(?:como|igual|conforme) (?:ao? )?(?:anunci|descri|foto|imagem)|nao condiz|enganos[oa]|nao corresponde",
    "praise": r"\brecomendo\b|\b(?:excelente|perfeito|adorei|amei|otimo|maravilhoso|satisfeit\w+|parabens|amei|bom produto|muito bom|boa qualidade)\b|chegou (?:bem )?antes",
}
CUE = {k: re.compile(v) for k, v in PATTERNS.items()}


def normalized(text):
    return "".join(c for c in unicodedata.normalize("NFKD", str(text).lower())
                   if not unicodedata.combining(c))


def keyword_flags(text):
    text = normalized(text)
    praise = re.sub(r"\bnao\s+(?:\w+\s+){0,2}(?:recomendo|satisfeit\w+|gost\w+)\b", "", text)
    return [int(bool(CUE[theme].search(praise if theme == "praise" else text))) for theme in THEMES]


def load_reviews(source):
    rev = source[["order_id", "review_id", "review_score", "review_comment_title", "review_comment_message",
                  "review_creation_date", "review_answer_timestamp"]].copy()
    rev = rev[rev["review_score"].notna()]
    rev = rev.sort_values(["review_answer_timestamp", "review_creation_date", "review_id", "review_score",
                           "review_comment_title", "review_comment_message"], na_position="last")
    rev = rev.drop_duplicates("order_id").reset_index(drop=True)
    return rev


def add_text(review):
    review = review.copy()
    title = review["review_comment_title"].fillna("").str.strip()
    msg = review["review_comment_message"].fillna("").str.strip()
    review["has_text"] = ((title != "") | (msg != "")).astype("int64")
    review["text"] = title.str.cat(msg, sep=" ").str.strip()
    return review


def sample_review(review):
    """150+50 early and 75+25 late, enriched for rare themes, deduped order/text."""
    rev = add_text(review)
    rev["date"] = pd.to_datetime(rev["review_answer_timestamp"])
    rev["normalized"] = rev["text"].map(lambda t: re.sub(r"\s+", " ", normalized(t)).strip())
    rev = rev[rev["date"].notna() & rev["normalized"].str.len().ge(12)]
    rev = rev.sort_values(["date", "order_id"]).drop_duplicates("normalized").reset_index(drop=True)
    labels = pd.DataFrame(rev["text"].map(keyword_flags).tolist(), columns=THEMES, index=rev.index)
    enriched = ["description_mismatch", "wrong_item", "defective", "never_arrived", "late_delivery", "praise"]
    cutoff = pd.Timestamp("2018-06-01")
    parts = []
    for split, mask, per_theme, rand_n in [("train", rev["date"] < cutoff, 25, 50),
                                          ("test", rev["date"] >= cutoff, 12, 28)]:
        chosen = []
        for i, theme in enumerate(enriched):
            pool = rev[mask & labels[theme].eq(1) & ~rev.index.isin(chosen)]
            chosen.extend(pool.sample(n=per_theme, random_state=710+i).index)
        pool = rev[mask & ~rev.index.isin(chosen)]
        chosen.extend(pool.sample(n=rand_n, random_state=727).index)
        part = rev.loc[chosen, ["order_id", "date", "text"]].sample(frac=1, random_state=91)
        part["split"] = split
        parts.append(part)
    sample = pd.concat(parts, ignore_index=True)
    sample.insert(0, "sample_id", range(1, len(sample) + 1))
    return sample


if __name__ == "__main__":
    name = "olist_order_reviews_dataset.csv"
    source_file = ROOT / "data" / name
    if source_file.is_file():
        source = pd.read_csv(source_file, keep_default_na=False, na_values=[""])
    else:
        with zipfile.ZipFile(ROOT.parent / "archive.zip") as archive:
            with archive.open(name) as f:
                source = pd.read_csv(f, keep_default_na=False, na_values=[""])
    sample = sample_review(load_reviews(source))
    sample.to_csv(ROOT / "notebooks" / "review_annotation_sample.csv", index=False)
