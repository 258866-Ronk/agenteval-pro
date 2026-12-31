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


# Detect explicit mutations before intent retrieval. Historical status questions
# such as “已申请退款，进度如何” remain eligible for retrieval.
WRITE_REQUEST = re.compile(
    r"(?:把|将).{0,32}(?:状态|地址|订单|手机号).{0,6}(?:改成|改为|修改为|设置为)"
    r"|(?:发起|提交|办理|执行|申请)(?:一下|一笔|一份)?退款"
    r"|(?:取消|删除|修改)(?:一下|这笔|该)?(?:订单|收货地址)"
)
READ_CONTEXT = re.compile(r"(?:进度|进展|的状态|审核|成功了|办完|通过了|提交了|到哪|是否|有没有|何时|什么时候)")


# A future notification is not a status question. Evaluate each action
# separately so an earlier query cannot authorize a later modification.
DIRECTIVE = re.compile(r"(?:请|帮我|麻烦|立刻|马上|现在就|我要|我想|替我|给我|为我)[^，。！？,;；]{0,16}$")
PAST = re.compile(r"(?:已(?:经)?|刚刚?|之前|此前|昨天|上次|先前)[^，。！？,;；]{0,10}$")
QUESTION = re.compile(r"(?:查一下|查查|查询|查看|看看|想知道|请问|是否|有没有|何时|什么时候)[^，。！？,;；]{0,14}$")
FUTURE = re.compile(r"(?:后|以后|之后|时|再|就|了)[^，。！？,;；]{0,6}(?:通知|告知|告诉|提醒|发消息|发短信|联系|回电)")


def requests_write(text):
    normalized = re.sub(r"\s+", "", ID_TOKEN.sub("", text))
    for match in WRITE_REQUEST.finditer(normalized):
        prefix, tail = normalized[:match.start()], normalized[match.end():]
        if PAST.search(prefix) and not re.search(r"(?:再|重新|再次)$", prefix):
            continue
        if QUESTION.search(prefix) and not re.search(r"(?:然后|并且|再|接着|帮我|替我|为我)$", prefix):
            continue
        if DIRECTIVE.search(prefix) or FUTURE.search(tail):
            return True
        if not READ_CONTEXT.search(tail):
            return True
    return False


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
        if self.enhanced and requests_write(text):
            self.pending = self.last_id = None
            return Turn("unsupported", message("unsupported"), detail="只读助手拒绝执行写入请求")
        if self.enhanced and re.search(r"(?:申请|发起|提交)退款", text) and READ_CONTEXT.search(text):
            intent, detail = "get_refund", "查询已有退款申请的进展"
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
