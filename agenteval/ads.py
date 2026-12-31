"""Bilingual, deterministic ad sandbox. No production clients or real currency."""
from dataclasses import asdict, dataclass
from decimal import Decimal, ROUND_HALF_UP
import re


@dataclass
class Campaign:
    budget: int = 100
    bid: int = 2
    active: bool = True
    impressions: int = 1000
    clicks: int = 50
    cost: int = 100
    revenue: int = 450


def metrics(c):
    def ratio(a, b):
        if not b:
            return None
        return float((Decimal(a) / Decimal(b)).quantize(Decimal(".01"), ROUND_HALF_UP))
    return dict(ctr_pct=ratio(100*c.clicks, c.impressions), cpc=ratio(c.cost, c.clicks),
                roas=ratio(c.revenue, c.cost))


class Sandbox:
    """One session owns one simulated account. Duplicate request IDs are idempotent."""
    def __init__(self):
        self.campaigns = {"A": Campaign(), "B": Campaign(budget=200),
                          "Z": Campaign(impressions=0, clicks=0, cost=0, revenue=0)}
        self.receipts = {}

    def state(self):
        return {k: asdict(v) for k, v in self.campaigns.items()}

    def ask(self, text, *, confirmed=False, authorized=True, fault=None, request_id="r1"):
        calls = []
        def reply(code, value=None):
            return {"code": code, "value": value, "calls": calls}

        if not authorized:
            return reply("denied")
        s = text.strip().lower()
        ids = set(re.findall(r"(?:广告活动|活动|campaign\s+)\s*([a-z])(?![a-z0-9])", s))
        if len(ids) != 1:
            return reply("clarify")
        cid = ids.pop().upper()
        if cid not in self.campaigns:
            return reply("not_found")
        campaign = self.campaigns[cid]
        commands = [name for name, pattern in (
            ("pause", r"暂停|\bpause\b"), ("resume", r"恢复|\bresume\b"),
            ("set", r"设为|调整为|改为|改成|\bset\b|\bchange\b"),
            ("increase", r"上调|增加|\bincrease\b")) if re.search(pattern, s)]
        if re.search(r"不要|勿|不许|\b(?:not|never)\b|don't", s):
            return reply("clarify")
        if not commands:
            if re.search(r"报表|表现|指标|metrics|performance|roas|cpc|ctr", s):
                calls.append(["metrics", cid])
                return reply("ok", metrics(campaign))
            if re.search(r"查询|查看|多少|show|get|what", s):
                calls.append(["read", cid])
                return reply("ok", dict(budget=campaign.budget, bid=campaign.bid, active=campaign.active))
            return reply("unsupported")
        signature = (cid, s)
        if request_id in self.receipts:
            old, result = self.receipts[request_id]
            return reply("duplicate",result) if old == signature else reply("conflict")
        if len(commands) != 1:
            return reply("clarify")
        op = commands[0]
        if op in ("pause", "resume"):
            if re.search(r"预算|出价|budget|bid", s):
                return reply("clarify")
            field, target = "active", op == "resume"
        else:
            # Distinguish “by 20%” from “to 20”. Bid is kept when explicitly unchanged.
            request = re.split(r"[.。;,，]\s*(?:keep|保持|出价不变)",s)[0]
            fields = [k for k,p in (("budget","预算|budget"),("bid","出价|\\bbid\\b"))
                      if re.search(p, request)]
            amounts = re.findall(r"[+-]?\d+(?:\.\d+)?", request)
            if len(fields) != 1 or len(amounts) != 1:
                return reply("clarify")
            field, amount = fields[0], Decimal(amounts[0])
            if op == "increase":
                if "%" not in request or amount <= 0 or amount > 10000:
                    return reply("invalid")
                amount = Decimal(getattr(campaign,field)) * (100+amount)/100
            elif "%" in request:
                return reply("invalid")
            lo, hi = (10,1000) if field == "budget" else (1,50)
            if not lo <= amount <= hi or amount != int(amount):
                return reply("invalid")
            target = int(amount)
        if not confirmed:
            return reply("confirm")
        calls.append(["update", cid, field, target])
        if fault == "reject":
            return reply("rejected")
        if fault == "unknown":
            calls.append(["receipt",request_id])
            return reply("unknown")
        setattr(campaign,field,target)
        self.receipts[request_id] = (signature,target)
        if fault == "lost_ack":
            calls.append(["receipt",request_id])
            return reply("verified",self.receipts[request_id][1])
        return reply("ok",target)
