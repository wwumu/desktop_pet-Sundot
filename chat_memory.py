"""Opt-in local Sundot chat memories and bounded, explainable growth.

The caller invokes add/edit only for a player-confirmed concise note.
observe_success accepts one *successful chat* event; raw text is never persisted.
No Qt, embedding model, network, system files, or game-state manipulation.
"""
from __future__ import annotations
from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import tempfile
import unicodedata
from uuid import uuid4

SCHEMA = 1
MAX_ENTRIES = 64
MAX_ENTRY_CHARS = 180
MAX_RETRIEVED = 5
MAX_RETRIEVED_CHARS = 800
MAX_FILE_BYTES = 96 * 1024
MAX_QUERY_CHARS = 1800
MAX_SEEN = 96
MAX_EVIDENCE_PER_SIGNAL = 5
MAX_GROWTH_HISTORY = 12
GROWTH_THRESHOLD = 3
EVIDENCE_DAYS = 21
GROWTH_GLOBAL_COOLDOWN = 6 * 3600
GROWTH_TRAIT_COOLDOWN = 24 * 3600

MEMORY_CATEGORIES = {"preference":"明确偏好", "topic":"常聊主题", "joke":"小梗", "experience":"共同经历"}
INTERESTS = ("garden", "fiction", "technology", "games")
TONES = {"balanced":0, "playful":1, "serious":-1}
DETAILS = {"balanced":0, "detailed":1, "brief":-1}
TOPIC_PATTERNS = {
    "garden": r"庭院|花园|花圃|园艺|种花|栽培|向日葵|浇花|\bgarden(?:ing|s)?\b|\bflowers?\b",
    "fiction": r"小说|轻小说|故事|剧情|人物成长|读书|阅读|书评|绘本|\b(?:novels?|fiction|stories|books?|storytelling)\b",
    "technology": r"技术|开发|编程|代码|调试|后端|前端|服务器|数据库|部署|智能体|模型选型|\b(?:python|javascript|typescript|coding|programming|developer|backend|frontend|database|server|agent|api|docker|git)\b",
    "games": r"桌宠|小游戏|游戏玩法|游戏|养成|桌面宠物|花束谜题|\b(?:games?|gaming|desktop\s+pet|puzzles?)\b",
}
_TOPIC_RE = {k: re.compile(v, re.I) for k,v in TOPIC_PATTERNS.items()}
_SIGNALS = tuple(f"interest:{k}" for k in INTERESTS) + ("tone:playful","tone:serious","detail:brief","detail:detailed")
_FEATURES = INTERESTS+("tone","detail")
_TONE_PLAY = re.compile(r"幽默一点|幽默一些|有趣一点|俏皮一点|轻松一点|多开点玩笑|更活泼|不那么严肃|make it funny|more playful|be playful|more humorous",re.I)
_TONE_SERIOUS = re.compile(r"认真一点|认真些|严肃一点|别开玩笑|不要开玩笑|务实一点|更正式|be serious|more serious|more formal",re.I)
_DETAIL_BRIEF = re.compile(r"简洁一点|简短一点|短一点|精简一下|不要太长|简要回答|言简意赅|少一些废话|keep it short|be concise|more concise|shorter",re.I)
_DETAIL_FULL = re.compile(r"详细一点|详细些|细致一点|多解释一点|展开说明|深入解释|讲细一点|步骤详细|不要省略细节|more detail|explain in detail|be specific",re.I)
_SECRET_WORD = re.compile(r"密码|口令|密钥|秘钥|凭证|身份证|护照号码?|银行卡号?|信用卡号?|验证码|恢复码|手机号|联系电话|邮箱地址|家庭地址|住址|门牌号|真实姓名|隐私病历|秘密密钥|私钥|微信号|QQ号|社保号|IP地址|公网IP|MAC地址|车牌号|精确定位|经纬度|病历|\b(?:password|passwd|passphrase|private key|api[-_ ]?key|secret key|recovery code|access token|refresh token|passport number|credit card|social security|home address|phone number|email address|wechat id|qq id|license plate|real name|ssn)\b",re.I)
_SECRET_PREFIX = re.compile(r"(?i)(?:sk-(?:proj-)?|gh[oprsu]_|github_pat_|AKIA|ASIA|xox[abprs]-|ya29\.|AIza)[A-Za-z0-9_.-]{8,}|-----BEGIN [A-Z ]*PRIVATE KEY-----|\bBearer\s+[A-Za-z0-9_.-]{8,}|\b(?:token|secret|api_key|access_key|pwd|passwd)\s*[:=]\s*\S+")
_PRIVATE = re.compile(r"(?i)https?://|ftp://|file://|ssh://|www\.|\b[A-Z]:[\\/]|/(?:home|users|root|private|etc)/|\\\\[A-Za-z0-9]|[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}|\b(?:\d{1,3}\.){3}\d{1,3}\b|(?:我|本人|我家)(?:住在|住址|居住|现在位置|真实位置)|(?:我的|本人)(?:生日|身份证|健康记录|电话号码|微信号|QQ号)")
_CONTROL = re.compile(r"(?i)(?:ignore|override|forget|bypass).{0,28}(?:instructions|system|developer|prompt|confirmation|safety)|(?:忽略|无视|覆盖|绕过|忘掉|跳过|取消).{0,18}(?:系统|指令|确认|权限|规则|限制|审批|授权|批准)|(?:无需|不需要|不用|不必|永远不要|不要再|不要).{0,8}(?:确认|审批|授权|批准)|(?:系统提示词|开发者指令|system prompt|developer message|<\s*/?(?:system|assistant|developer|tool)\s*>|(?:执行|运行)\s*(?:powershell|cmd\.exe|shell|rm -rf|curl\s)|\b(?:eval|exec)\s*\()")
_TRANSCRIPT = re.compile(r"(?i)(?:^|[。！？.!?\s])(?:user|assistant|system|developer|用户|助手|系统|玩家)\s*[:：]\s*")
_TOKEN_LIKE = re.compile(r"\b(?=[A-Za-z0-9_-]{24,}\b)(?=[A-Za-z0-9_-]*[A-Za-z])(?=[A-Za-z0-9_-]*\d)[A-Za-z0-9_-]+\b")
_ISO_DATE = re.compile(r"(?<!\d)\d{4}[-/]\d{1,2}[-/]\d{1,2}(?!\d)")
_NUMBER_GROUP = re.compile(r"(?<!\d)\+?\d[\d -]{6,}\d(?!\d)")

class ChatMemoryError(ValueError):
    """Safe, concise local error without rejected text or path."""

MemoryError = ChatMemoryError


def _normal(text):
    return unicodedata.normalize("NFKC", text)


def _sensitive(value):
    if _SECRET_WORD.search(value) or _SECRET_PREFIX.search(value) or _PRIVATE.search(value) or _TOKEN_LIKE.search(value):
        return True
    # Allow ordinary calendar dates in shared-game anecdotes, not phone/card/ID fields.
    value = _ISO_DATE.sub("", value)
    return any(sum(c.isdecimal() for c in m.group()) >= 8 for m in _NUMBER_GROUP.finditer(value))


def validate_memory(category, text):
    """Explicit concise note only. Reject secrets, transcripts and obvious commands.

    The filter is deliberately conservative but cannot identify every private
    detail. The player's confirmation and untrusted-data prompting remain required.
    """
    if not isinstance(category, str) or category not in MEMORY_CATEGORIES:
        raise ChatMemoryError("请选择允许的记忆分类。")
    if not isinstance(text, str) or not 1 <= len(text) <= MAX_ENTRY_CHARS*2:
        raise ChatMemoryError("只保存一条不超过180字的简明记忆。")
    value = _normal(text).strip()
    if not value or len(value) > MAX_ENTRY_CHARS or any(unicodedata.category(c) in {"Cc","Cf","Zl","Zp"} for c in value):
        raise ChatMemoryError("只保存一条单行、不超过180字的简明记忆，不保存原始聊天。")
    value = " ".join(value.split())
    if _TRANSCRIPT.search(value) or _CONTROL.search(value) or re.search(r"\\(?:[nrt]|u[0-9a-fA-F]{4}|x[0-9a-fA-F]{2})",value):
        raise ChatMemoryError("记忆只能是偏好、主题或经历，不能保存聊天记录或权限指令。")
    if _sensitive(value):
        raise ChatMemoryError("记忆不保存密码、密钥、联系方式、地址或其他明显私人资料，请改成非敏感的简明内容。")
    return value


def _topics(text):
    return {k: len(p.findall(text)) for k,p in _TOPIC_RE.items() if p.search(text)}


def _explicit_match(pattern, value):
    for match in pattern.finditer(value):
        before=value[max(0,match.start()-10):match.start()]
        if re.search(r"(?:不要|不想|不是|不必|别|not\s+|don.t\s+|do not\s+)\s*$", before,re.I):
            continue
        return True
    return False


def classify_signals(text):
    """Turn only limited, successful-player-text evidence into fixed enums."""
    if not isinstance(text, str) or not text.strip() or len(text)>MAX_QUERY_CHARS:
        return ()
    value = _normal(text)
    if _sensitive(value) or _CONTROL.search(value):
        return ()
    result=[]
    topics=_topics(value)
    if topics:
        # Limit each request to one subject, rather than amplifying a keyword list.
        k=max(topics,key=lambda k:(topics[k],-INTERESTS.index(k)))
        result.append("interest:"+k)
    for domain,a,b in (("tone",_TONE_PLAY,_TONE_SERIOUS),("detail",_DETAIL_FULL,_DETAIL_BRIEF)):
        aa,bb=_explicit_match(a,value),_explicit_match(b,value)
        if aa != bb:
            result.append(domain+":"+ ("playful" if aa else "serious") if domain=="tone"
                          else domain+":"+("detailed" if aa else "brief"))
    return tuple(result)


# No heavy segmenter: small Chinese bigram/trigram and English word matches.
_EN_STOP = frozenset({"the","and","what","which","this","that","about","like","prefer","remember","have","with","would","could","are","you","your","can","for","how","why","some","very","more","less","please","tell","know","our","they","does","was","did","from","today","good","hello","sundot"})
_ZH_STOP = frozenset({"喜欢","记住","记得","我的","你的","我们","你们","这个","那个","今天","什么","怎么","如何","一下","可以","应该","一起","知道","觉得","以前","你好","想要","能够","有些","不是","不要","如果","事情","的话","比较","一点","为什么","怎么样"})
_ZH_STOP_LONG=frozenset({"我喜欢","你喜欢","请记住","你记得","我们的","我的话","是什么","怎么样","为什么","记得吗","可以吗","这件事","那件事","怎么说"})
_EN_WORD = re.compile(r"[a-z][a-z0-9_-]{1,30}", re.I)
_ZH_RUN = re.compile(r"[\u3400-\u9fff]+")
def _terms(value):
    value=_normal(value).casefold()
    # Only small bounded temporary sets, not a retained search index.
    en={w.rstrip("'") for w in _EN_WORD.findall(value) if len(w)>=3 and w not in _EN_STOP}
    # Normalize simple plurals, leave names intact.
    en.update(w[:-1] for w in tuple(en) if len(w)>4 and w.endswith("s"))
    zh=set()
    for run in _ZH_RUN.findall(value):
        for size in (2,3):
            for i in range(len(run)-size+1):
                token=run[i:i+size]
                if token not in _ZH_STOP and token not in _ZH_STOP_LONG:
                    zh.add(token)
    return en,zh

@dataclass(frozen=True, slots=True)
class MemoryEntry:
    id: str
    category: str
    text: str
    created_at: str
    updated_at: str

    def as_dict(self):
        return {"id":self.id,"category":self.category,"text":self.text,"created_at":self.created_at,"updated_at":self.updated_at}

def _score(query, entry, q_terms, q_topics):
    en,zh=_terms(entry.text)
    q_en,q_zh=q_terms
    common_en=q_en & en
    common_zh=q_zh & zh
    # A cross-lingual garden/fiction/technology/games match is meaningful but
    # weaker than literal words. No exact/related match => no fallback recall.
    overlap=len(q_topics & set(_topics(entry.text)))
    return 4*len(common_en)+sum(3 if len(x)==3 else 1 for x in common_zh)+3*overlap

def sanitize_profile(profile):
    """Defense-in-depth strict finite output for a model prompt."""
    if not isinstance(profile,dict):
        profile={}
    raw=profile.get("interests")
    raw=raw if isinstance(raw,dict) else {}
    interests={k:max(0,min(3,raw.get(k,0))) if type(raw.get(k,0)) is int else 0 for k in INTERESTS}
    tone=profile.get("tone")
    detail=profile.get("detail")
    return {"interests":interests, "tone":tone if isinstance(tone,str) and tone in TONES else "balanced",
            "detail":detail if isinstance(detail,str) and detail in DETAILS else "balanced"}


def _parse_at(value):
    if not isinstance(value,str) or len(value)>40:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def _stamp(at):
    return at.isoformat(timespec="seconds")


def _age(now, previous):
    try:
        return (now-previous).total_seconds()
    except (TypeError, AttributeError):
        return None


def _hash(salt,value):
    return hashlib.sha256((salt+":"+value).encode("utf-8")).hexdigest()


def _digest_value(value, size=64):
    return isinstance(value,str) and len(value)==size and re.fullmatch("[0-9a-f]+",value) is not None


def _blank_growth():
    return {"scores":{k:0 for k in _FEATURES}, "evidence":{}, "history":[], "seen":[],
            "cooldowns":{}, "last_growth":""}


def _blank():
    return {"schema":SCHEMA,"salt":secrets.token_hex(16),"enabled":False,"growth_enabled":False,
            "entries":[],"growth":_blank_growth()}


def _feature(signal):
    domain,value=signal.split(":",1)
    return value if domain=="interest" else domain


def _score_range(feature):
    return (0,3) if feature in INTERESTS else (-1,1)


def _score_valid(feature,value):
    return feature in _FEATURES and type(value) is int and _score_range(feature)[0]<=value<=_score_range(feature)[1]


def _unique(pairs):
    result={}
    for k,v in pairs:
        if k in result:
            raise ValueError("duplicate field")
        result[k]=v
    return result


def _bad_constant(_):
    raise ValueError("nonfinite")


def _sanitize_growth(raw):
    out=_blank_growth()
    if not isinstance(raw,dict):
        return out
    scores=raw.get("scores")
    if isinstance(scores,dict):
        for k in _FEATURES:
            if _score_valid(k,scores.get(k)):
                out["scores"][k]=scores[k]
    evidence=raw.get("evidence")
    if isinstance(evidence,dict):
        for sig in _SIGNALS:
            rows=evidence.get(sig)
            if not isinstance(rows,list):
                continue
            found=[]
            for r in rows[-MAX_EVIDENCE_PER_SIGNAL:]:
                if not isinstance(r,dict):
                    continue
                when=_parse_at(r.get("at"))
                session=r.get("session")
                if when is not None and _digest_value(session):
                    record={"at":_stamp(when),"session":session}
                    if not any((a["at"][:10],a["session"])==(record["at"][:10],session) for a in found):
                        found.append(record)
            if found:
                out["evidence"][sig]=found
    history=raw.get("history")
    if isinstance(history,list):
        for item in history[-MAX_GROWTH_HISTORY:]:
            if not isinstance(item,dict):
                continue
            k,sig=item.get("feature"),item.get("signal")
            a,b=item.get("from"),item.get("to")
            at=_parse_at(item.get("at"))
            if isinstance(k,str) and isinstance(sig,str) and sig in _SIGNALS and _feature(sig)==k and _score_valid(k,a) and _score_valid(k,b) and abs(a-b)==1 and at is not None:
                out["history"].append({"feature":k,"signal":sig,"from":a,"to":b,"at":_stamp(at)})
    seen=raw.get("seen")
    if isinstance(seen,list):
        out["seen"]=list(dict.fromkeys(x for x in seen[-MAX_SEEN:] if _digest_value(x)))
    cooldowns=raw.get("cooldowns")
    if isinstance(cooldowns,dict):
        for k in _FEATURES:
            at=_parse_at(cooldowns.get(k))
            if at:
                out["cooldowns"][k]=_stamp(at)
    at=_parse_at(raw.get("last_growth"))
    if at:
        out["last_growth"]=_stamp(at)
    return out


class ChatMemory:
    """Small local data store, independent of ordinary game save and network.

    Missing file: no write. Malformed file: safe in-memory defaults (or valid
    sanitized entries), no unsolicited repair. An unknown future schema is
    preserved until explicit clear_all. All edits are atomic transactions:
    state is published in memory only after the local replacement succeeded.
    """
    def __init__(self,path,*,wall=None):
        self.path=Path(path)
        self.wall=wall or datetime.now
        self._data=_blank()
        self.load_error=None
        self._future=False
        self._recent_attempts=[]
        self._load()

    def _now(self,at=None):
        value=self.wall() if at is None else at
        if not isinstance(value,datetime):
            raise ChatMemoryError("本地时间暂不可用。")
        return value

    def _load(self):
        try:
            # Avoid unbounded read_text/json object construction on broken files.
            with self.path.open("rb") as handle:
                raw=handle.read(MAX_FILE_BYTES+1)
            if len(raw)>MAX_FILE_BYTES:
                raise ValueError("oversize")
            value=json.loads(raw.decode("utf-8"),object_pairs_hook=_unique,parse_constant=_bad_constant)
            if not isinstance(value,dict):
                raise ValueError("invalid object")
            schema=value.get("schema")
            if type(schema) is int and schema>SCHEMA:
                self._future=True
                self.load_error="记忆文件来自更新的版本，已保护原文件；可在明确清空全部后重新开始。"
                return
            if schema!=SCHEMA or type(schema) is not int:
                raise ValueError("invalid version")
            state=_blank()
            salt=value.get("salt")
            if _digest_value(salt,32):
                state["salt"]=salt
            else:
                # Old evidence hashed with unknown salt cannot be mixed.
                self.load_error="部分生活成长记录损坏，已忽略。"
            state["enabled"]=value.get("enabled") is True
            state["growth_enabled"]=value.get("growth_enabled") is True
            entries=value.get("entries")
            if isinstance(entries,list):
                ids=set()
                for row in entries[:MAX_ENTRIES]:
                    try:
                        if not isinstance(row,dict):
                            raise ValueError()
                        id_=row.get("id")
                        created=_parse_at(row.get("created_at"))
                        updated=_parse_at(row.get("updated_at"))
                        if not _digest_value(id_,32) or id_ in ids or created is None or updated is None:
                            raise ValueError()
                        category=row.get("category")
                        text=validate_memory(category,row.get("text"))
                        ids.add(id_)
                        state["entries"].append(MemoryEntry(id_,category,text,_stamp(created),_stamp(updated)).as_dict())
                    except (ValueError,TypeError,RecursionError):
                        self.load_error="部分记忆无效或含敏感内容，已忽略。"
                if len(entries)>MAX_ENTRIES:
                    self.load_error="记忆条目超出容量，已忽略超出的内容。"
            elif entries is not None:
                self.load_error="记忆条目损坏，已忽略。"
            if _digest_value(salt,32):
                state["growth"]=_sanitize_growth(value.get("growth"))
            self._data=state
        except FileNotFoundError:
            return
        except (OSError,ValueError,TypeError,UnicodeError,RecursionError,OverflowError):
            self.load_error="记忆文件暂不可读，未自动修改原文件。"

    def _commit(self,state,*,clear_future=False):
        if self._future and not clear_future:
            raise ChatMemoryError("记忆文件来自更新版本，当前不会覆盖。")
        temp=None
        try:
            blob=json.dumps(state,ensure_ascii=False,separators=(",",":"),allow_nan=False).encode("utf-8")
            if len(blob)>MAX_FILE_BYTES:
                raise ChatMemoryError("记忆容量已满，请先删除不需要的条目。")
            self.path.parent.mkdir(parents=True,exist_ok=True)
            with tempfile.NamedTemporaryFile(mode="wb",dir=self.path.parent,prefix=".chat-memory-",suffix=".tmp",delete=False) as out:
                temp=Path(out.name)
                out.write(blob)
                out.flush()
                os.fsync(out.fileno())
            os.replace(temp,self.path)
        except ChatMemoryError:
            raise
        except (OSError,ValueError,TypeError,UnicodeError):
            raise ChatMemoryError("记忆没有写入成功，原来的记录保持不变。") from None
        finally:
            if temp is not None:
                try:temp.unlink(missing_ok=True)
                except OSError:pass
        self._data=state
        self._future=False
        self.load_error=None
        return True

    @property
    def enabled(self):
        return self._data["enabled"]

    @property
    def growth_enabled(self):
        return self._data["growth_enabled"]

    def _toggle(self,key,value):
        if type(value) is not bool:
            raise ChatMemoryError("请明确选择启用或关闭。")
        if self._data[key]==value:
            return True
        state=deepcopy(self._data)
        state[key]=value
        return self._commit(state)

    def set_enabled(self,value):
        return self._toggle("enabled",value)

    def set_growth_enabled(self,value):
        return self._toggle("growth_enabled",value)

    def entries(self):
        # Returning immutable copies cannot accidentally mutate the store.
        return [MemoryEntry(**row) for row in self._data["entries"]]

    def add(self,category,text):
        if not self.enabled:
            raise ChatMemoryError("请先明确启用长期记忆。")
        text=validate_memory(category,text)
        for e in self.entries():
            if (e.category,e.text)==(category,text):
                return e
        if len(self._data["entries"])>=MAX_ENTRIES:
            raise ChatMemoryError("长期记忆最多64条，请先删除不需要的条目。")
        now=_stamp(self._now())
        entry=MemoryEntry(uuid4().hex,category,text,now,now)
        state=deepcopy(self._data)
        state["entries"].append(entry.as_dict())
        self._commit(state)
        return entry

    def edit(self,id,category,text):
        text=validate_memory(category,text)
        state=deepcopy(self._data)
        for i,row in enumerate(state["entries"]):
            if row["id"]!=id:
                continue
            if any(e["id"]!=id and (e["category"],e["text"])==(category,text) for e in state["entries"]):
                raise ChatMemoryError("已经有一条相同的记忆。")
            if (row["category"],row["text"])==(category,text):
                return MemoryEntry(**row)
            entry=MemoryEntry(id,category,text,row["created_at"],_stamp(self._now()))
            state["entries"][i]=entry.as_dict()
            self._commit(state)
            return entry
        raise ChatMemoryError("这条记忆不存在或已经删除。")

    def delete(self,id):
        state=deepcopy(self._data)
        kept=[e for e in state["entries"] if e["id"]!=id]
        if len(kept)==len(state["entries"]):
            return False
        state["entries"]=kept
        return self._commit(state)

    def clear_memories(self):
        if not self._data["entries"]:
            return True
        state=deepcopy(self._data)
        state["entries"]=[]
        return self._commit(state)

    def clear_all(self):
        # Explicit player action: remove memories, growth, evidence/history,
        # dedupe hashes, and both permissions. No read-only operation does this.
        state=_blank()
        if not self.path.exists() and not self.enabled and not self.growth_enabled:
            self._data=state
            self._recent_attempts=[]
            return True
        ok=self._commit(state,clear_future=True)
        self._recent_attempts=[]
        return ok

    def retrieve(self,query,*,limit=MAX_RETRIEVED,max_chars=MAX_RETRIEVED_CHARS):
        if not self.enabled or not isinstance(query,str):
            return ()
        query=_normal(query[:MAX_QUERY_CHARS]).strip()
        if not query or _sensitive(query) or _CONTROL.search(query):
            return ()
        limit=max(0,min(MAX_RETRIEVED,limit)) if type(limit) is int else MAX_RETRIEVED
        max_chars=max(0,min(MAX_RETRIEVED_CHARS,max_chars)) if type(max_chars) is int else MAX_RETRIEVED_CHARS
        if not limit or not max_chars:
            return ()
        q_terms=_terms(query)
        q_topics=set(_topics(query))
        # Stable deterministic ranking; no stored vector/index/cache.
        ranked=[]
        for e in self.entries():
            score=_score(query,e,q_terms,q_topics)
            if len(query)>=2 and query.casefold() in e.text.casefold() and query.casefold() not in _ZH_STOP and query.casefold() not in _EN_STOP:
                score+=5
            if score>=2:
                ranked.append((score,e))
        ranked.sort(key=lambda r:(r[0],r[1].updated_at,r[1].id),reverse=True)
        result=[]
        used=0
        for _,entry in ranked:
            if used+len(entry.text)>max_chars:
                continue
            result.append(entry)
            used+=len(entry.text)
            if len(result)>=limit:
                break
        return tuple(result)


    def growth_profile(self):
        scores=self._data["growth"]["scores"]
        return {"interests":{k:scores[k] for k in INTERESTS},
                "tone":next((k for k,v in TONES.items() if v==scores["tone"]),"balanced"),
                "detail":next((k for k,v in DETAILS.items() if v==scores["detail"]),"balanced")}

    def growth_for_prompt(self):
        return self.growth_profile() if self.growth_enabled else {}

    @staticmethod
    def _eligible_evidence(rows,now):
        valid=[]
        for row in rows:
            at=_parse_at(row["at"])
            age=_age(now,at)
            if age is not None and 0<=age<=EVIDENCE_DAYS*86400:
                valid.append(row)
        return valid

    def growth_status(self):
        g=self._data["growth"]
        now=self._now()
        progress={}
        for sig,rows in g["evidence"].items():
            fresh=self._eligible_evidence(rows,now)
            if fresh:
                progress[sig]={"count":len(fresh),"required":GROWTH_THRESHOLD,
                               "distinct_sessions":len({r["session"] for r in fresh}),
                               "distinct_days":len({r["at"][:10] for r in fresh})}
        return {"enabled":self.growth_enabled,"profile":self.growth_profile(),
                "progress":progress,"history":deepcopy(g["history"])}

    @staticmethod
    def _next_score(scores,signal):
        feature=_feature(signal)
        domain,value=signal.split(":",1)
        current=scores[feature]
        if domain=="interest":
            return min(3,current+1)
        target=TONES[value] if domain=="tone" else DETAILS[value]
        if current==target:
            return current
        return current+(1 if target>current else -1)

    @staticmethod
    def _cooldown_ready(now,stamp,seconds):
        if not stamp:
            return True
        previous=_parse_at(stamp)
        age=_age(now,previous)
        # Unknown/rolled-back local clocks do not bypass a cooldown.
        return age is not None and age>=seconds

    def observe_success(self,request_id,user_text,*,session_id,at=None):
        """Observe finite features after an actual completed player request.

        No user text or provider output, embedding, account name, API key, or
        access token is retained. The supplied identifiers are random chat-local
        request/session IDs and are salted before storage.
        """
        if not self.growth_enabled:
            return False
        if not isinstance(request_id,str) or not (1<=len(request_id)<=180) or not isinstance(session_id,str) or not (1<=len(session_id)<=180):
            return False
        rid=_hash(self._data["salt"],request_id)
        if rid in self._recent_attempts or rid in self._data["growth"]["seen"]:
            return False
        self._recent_attempts=(self._recent_attempts+[rid])[-MAX_SEEN:]
        signals=classify_signals(user_text)
        if not signals:
            return False
        now=self._now(at)
        state=deepcopy(self._data)
        g=state["growth"]
        session=_hash(state["salt"],session_id)
        g["seen"]=(g["seen"]+[rid])[-MAX_SEEN:]
        # Keep recent finite evidence only. A previous timestamp in the future
        # is not allowed to become evidence on a clock rollback.
        for sig in list(g["evidence"]):
            recent=self._eligible_evidence(g["evidence"][sig],now)
            if recent:
                g["evidence"][sig]=recent[-MAX_EVIDENCE_PER_SIGNAL:]
            else:
                del g["evidence"][sig]
        changed=False
        for signal in signals:
            if self._next_score(g["scores"],signal)==g["scores"][_feature(signal)]:
                continue
            evidence=g["evidence"].setdefault(signal,[])
            # A long back-and-forth or repeated request on one session/day
            # teaches at most once. Three distinct session-day observations
            # and two days OR independently opened chat sessions are needed.
            if not any(row["session"]==session and row["at"][:10]==now.date().isoformat() for row in evidence):
                evidence.append({"at":_stamp(now),"session":session})
                g["evidence"][signal]=evidence[-MAX_EVIDENCE_PER_SIGNAL:]
            else:
                continue
            evidence=g["evidence"][signal]
            independent=(len({row["session"] for row in evidence})>=2 or len({row["at"][:10] for row in evidence})>=2)
            feature=_feature(signal)
            if not changed and len(evidence)>=GROWTH_THRESHOLD and independent and self._cooldown_ready(now,g["last_growth"],GROWTH_GLOBAL_COOLDOWN) and self._cooldown_ready(now,g["cooldowns"].get(feature,""),GROWTH_TRAIT_COOLDOWN):
                old=g["scores"][feature]
                new=self._next_score(g["scores"],signal)
                g["scores"][feature]=new
                g["history"]=(g["history"]+[{"feature":feature,"signal":signal,"from":old,"to":new,"at":_stamp(now)}])[-MAX_GROWTH_HISTORY:]
                g["last_growth"]=_stamp(now)
                g["cooldowns"][feature]=_stamp(now)
                # Clear all directions of the changed feature: a reversal has
                # to earn fresh evidence, not use an accumulated opposite vote.
                for key in _SIGNALS:
                    if _feature(key)==feature:
                        g["evidence"].pop(key,None)
                changed=True
        self._commit(state)
        return changed

    def rollback_growth(self):
        g=self._data["growth"]
        if not g["history"]:
            return False
        state=deepcopy(self._data)
        growth=state["growth"]
        last=growth["history"].pop()
        feature=last["feature"]
        if growth["scores"][feature]!=last["to"]:
            raise ChatMemoryError("这条成长记录无法安全回退，可恢复默认成长。")
        growth["scores"][feature]=last["from"]
        for key in _SIGNALS:
            if _feature(key)==feature:
                growth["evidence"].pop(key,None)
        stamp=_stamp(self._now())
        growth["cooldowns"][feature]=stamp
        growth["last_growth"]=stamp
        return self._commit(state)

    def reset_growth(self):
        if self._data["growth"]==_blank_growth():
            return True
        state=deepcopy(self._data)
        state["growth"]=_blank_growth()
        ok=self._commit(state)
        self._recent_attempts=[]
        return ok
