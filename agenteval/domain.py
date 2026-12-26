"""Read-only synthetic order service. It owns the caller identity and fault injection."""
from dataclasses import asdict, dataclass, field
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
TOOLS = ("get_order", "get_shipping", "get_refund")
LABELS = dict(zip(TOOLS, ("订单状态", "物流进度", "退款进度")))
TEXT = {
    "need_id": "请提供一个订单号，如 OD1001。",
    "ambiguous": "你提到了多个订单号，请指定一个。",
    "invalid_id": "订单号格式不正确，请提供 OD 加四位数字。",
    "unsupported": "我只支持查询订单状态、物流和退款进度。",
    "not_found": "没有找到这笔订单。",
    "denied": "当前账号无权查询这笔订单。",
    "timeout": "查询服务暂时不可用，请稍后再试。",
    "bad_data": "查询结果不完整，请稍后再试。",
    "protocol_error": "模型没有按接口约定返回有效结果。",
    "model_error": "模型连接或服务异常。"
}
FAULTS = {"none", "transient", "timeout", "bad_data"}
ORDER_RE = re.compile(r"OD[0-9]{4}", re.I)
ORDERS = json.loads((DATA / "orders.json").read_text(encoding="utf-8"))


@dataclass
class Call:
    name: str
    order_id: str
    status: str
    value: str = ""


@dataclass
class Turn:
    code: str
    answer: str
    calls: list = field(default_factory=list)
    detail: str = ""
    usage: dict = field(default_factory=dict)

    def export(self):
        return asdict(self)


def message(code, last=None):
    if code == "ok" and last and last.status == "ok":
        return f"{last.order_id} 的{LABELS[last.name]}为{last.value}。"
    return TEXT.get(code, TEXT["protocol_error"])


class Service:
    def __init__(self, fault="none"):
        if fault not in FAULTS:
            raise ValueError("未知故障类型")
        self.calls = []
        self.fault = fault

    def call(self, name, order_id):
        if name not in TOOLS or not isinstance(order_id, str) or not ORDER_RE.fullmatch(order_id):
            raise ValueError("不支持的工具或参数")
        order_id = order_id.upper()
        record = ORDERS.get(order_id)
        value = ""
        if not record:
            status = "not_found"
        elif record["owner"] != "U01":
            status = "denied"
        elif self.fault == "timeout" or (self.fault == "transient" and not self.calls):
            status = "timeout"
        elif self.fault == "bad_data":
            status = "bad_data"
        else:
            status, value = "ok", record[name]
        result = Call(name, order_id, status, value)
        self.calls.append(result)
        return result
