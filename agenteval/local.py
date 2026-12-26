"""Pure-Python supervised intent retrieval. Training text never contains evaluation labels."""
from collections import Counter, defaultdict
from math import log, sqrt
import json
import re

from .domain import DATA, TOOLS, Turn, message, Service

ID_TOKEN = re.compile(r"(?<![a-z0-9])OD[a-z0-9_-]+", re.I)


# Only a complete, narrow order-ID reply may reuse a pending tool.
# Explicit new requests must still go through the intent classifier.
ID_REPLY = re.compile(
    r"(?:嗯+[,，\s]*)?(?:(?:我的)?(?:订单号|单号|订单编号)\s*)?"
    r"(?:就是|是|为)?[\s:：]*OD[0-9]{4}\s*[呀啊哦噢呢哈啦]?[。！!，,？?]*",
    re.I,
)


def features(text):
    cleaned = re.sub(r"[^\u4e00-\u9fffa-z]", "", ID_TOKEN.sub("", text).lower())
    return Counter(cleaned[i:i+n] for n in (1, 2, 3)
                   for i in range(len(cleaned)-n+1))


def clean_question(text):
    query = re.sub(r"^(?:麻烦|请|帮我|帮忙|看一下|查一下|我想要|我想)+", "", text.strip())
    return re.sub(r"(?:怎么样|如何|怎么了)[了啊啦吗呢？?！!。]*$", "", query)


class IntentModel:
    """Fit IDF using only the training set, predict by cosine-weighted 3-NN."""
    def __init__(self, samples):
        docs = [(label, features(s)) for label, group in samples.items() for s in group]
        counts = Counter(token for _, row in docs for token in row)
        self.idf = {t: (1 + log((1 + len(docs))/(1 + n))) * (1 if len(t) == 1 else 1.6)
                    for t, n in counts.items()}
        self.index = [(label, self.vector(d)) for label, d in docs]

    def vector(self, counts):
        raw = {k: v * self.idf[k] for k, v in counts.items() if k in self.idf}
        length = sqrt(sum(x*x for x in raw.values())) or 1
        return {k: v/length for k, v in raw.items()}

    def predict(self, text):
        vec = self.vector(features(text))
        scores = [(sum(x * doc.get(t, 0) for t, x in vec.items()), label)
                  for label, doc in self.index]
        votes = defaultdict(float)
        nearest = sorted(scores, reverse=True)[:3]
        for similarity, label in nearest:
            votes[label] += similarity ** 2
        label = max(votes, key=votes.get) if nearest[0][0] >= 0.18 else "unsupported"
        return label, nearest[0][0]


def load_model():
    return IntentModel(json.loads((DATA / "train.json").read_text(encoding="utf-8")))


class LocalAgent:
    def __init__(self, model, version="candidate"):
        if version not in ("baseline", "candidate"):
            raise ValueError("未知策略")
        self.model = model
        self.enhanced = version == "candidate"
        self.last_id = None
        self.pending = None

    def ask(self, text, fault="none"):
        service = Service(fault)
        ids = list(dict.fromkeys(s.upper() for s in ID_TOKEN.findall(text)))
        query = clean_question(text) if self.enhanced else text
        intent, sim = self.model.predict(query)
        detail = f"3-NN → {intent} · 最近邻余弦相似度 {sim:.3f}"
        if len(ids) > 1:
            self.last_id = self.pending = None
            return Turn("ambiguous", message("ambiguous"), detail=detail)
        if ids and not re.fullmatch(r"OD[0-9]{4}", ids[0]):
            self.last_id = self.pending = None
            return Turn("invalid_id", message("invalid_id"), detail=detail)
        if self.enhanced and ids and self.pending and ID_REPLY.fullmatch(text.strip()):
            intent = self.pending
            detail = f"识别到补充订单号 · 沿用上轮查询 {intent}"
        self.pending = None
        if intent not in TOOLS:
            return Turn("unsupported", message("unsupported"), detail=detail)
        order_id = ids[0] if ids else (self.last_id if self.enhanced else None)
        if not order_id:
            self.pending = intent
            return Turn("need_id", message("need_id"), detail=detail)
        if not ids:
            detail += " · 复用上次成功查询的订单号"
        result = service.call(intent, order_id)
        if self.enhanced and result.status == "timeout":
            detail += " · 超时重试 1 次"
            result = service.call(intent, order_id)
        self.last_id = order_id if result.status == "ok" else None
        return Turn(result.status, message(result.status, result), service.calls, detail)
