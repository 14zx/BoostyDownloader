"""Read-only adapter for the unofficial Boosty v1 web API."""
import json
import re
import uuid
from urllib import request, error, parse
from datetime import datetime, timezone
from html.parser import HTMLParser

BASE = "https://api.boosty.to/v1/"
SLUG = re.compile(r"[A-Za-z0-9_.-]{1,100}\Z")
POST_ID = re.compile(r"[0-9a-fA-F-]{36}\Z")
MAX_PAGES = 100

class BoostyError(Exception):
    def __init__(self, message, status=502):
        super().__init__(message)
        self.status = status

def blog_slug(value):
    value = str(value or "").strip()
    if value.startswith("@"):
        value = value[1:]
    if "://" in value or value.lower().startswith(("boosty.to/", "www.boosty.to/")):
        try:
            u = parse.urlsplit(value if "://" in value else "https://" + value)
            if u.scheme not in ("http", "https") or u.hostname not in ("boosty.to", "www.boosty.to") or u.username or u.password:
                raise ValueError()
            value = parse.unquote(u.path.strip("/").split("/")[0])
        except ValueError:
            raise BoostyError("Введите ссылку boosty.to/имя-автора.", 400) from None
    if not SLUG.fullmatch(value) or value in (".", "..") or value.lower() in ("app", "login", "user", "settings"):
        raise BoostyError("Некорректное имя автора Boosty.", 400)
    return value.lower()

def normalize_token(value):
    if not isinstance(value, str):
        raise BoostyError("Введите access token из вашего config.json.", 400)
    value = value.strip()
    if value.lower().startswith("bearer "):
        value = value[7:].strip()
    if not 10 <= len(value) <= 8192 or not re.fullmatch(r"[!-~]+", value):
        raise BoostyError("Некорректный access token.", 400)
    return value

def clean(value, maxlen=250):
    return " ".join(value.split())[:maxlen] if isinstance(value, str) else ""

def image_url(value):
    if not isinstance(value, str):
        return ""
    try:
        u = parse.urlsplit(value)
        if u.scheme == "https" and u.hostname and (u.hostname == "boosty.to" or u.hostname.endswith(".boosty.to")) and not u.username and not u.password:
            return value[:2048]
    except ValueError:
        pass
    return ""

def author_info(blog, fallback="", source="manual", level=""):
    if not isinstance(blog, dict):
        raise BoostyError("Boosty вернул неизвестный формат профиля.")
    owner = blog.get("owner") if isinstance(blog.get("owner"), dict) else {}
    slug = blog_slug(blog.get("blogUrl") or fallback)
    return {
        "slug": slug, "name": clean(blog.get("title")) or clean(owner.get("name")) or slug,
        "avatar_url": image_url(owner.get("avatarUrl") or blog.get("avatarUrl")),
        "cover_url": image_url(blog.get("coverUrl")),
        "origin": source, "level": clean(level),
    }

class _PlainText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
    def handle_data(self, value):
        self.parts.append(value)
    def handle_starttag(self, tag, attrs):
        if tag in {"br", "p", "div", "li"}:
            self.parts.append("\n")


def post_excerpt(blocks):
    """Only plain text already returned for an accessible post, never media URLs."""
    parts = []
    for block in blocks if isinstance(blocks, list) else []:
        if not isinstance(block, dict) or block.get("type") != "text":
            continue
        value = block.get("content") or block.get("text")
        if not isinstance(value, str):
            continue
        # Some text blocks serialize Draft.js-style text; ignore unknown JSON objects.
        if value.lstrip().startswith(("{", "[")):
            try:
                rich = json.loads(value)
                if isinstance(rich, dict) and isinstance(rich.get("blocks"), list):
                    value = "\n".join(b.get("text", "") for b in rich["blocks"]
                                      if isinstance(b, dict) and isinstance(b.get("text"), str))
                else:
                    continue
            except ValueError:
                pass
        try:
            parser = _PlainText()
            parser.feed(value[:6000])
            value = "".join(parser.parts)
        except (ValueError, AssertionError):
            pass
        value = "\n".join(" ".join(line.split()) for line in value.splitlines()).strip()
        if value:
            parts.append(value)
        if sum(map(len, parts)) >= 1200:
            break
    return "\n\n".join(parts)[:1200]


def publication_date(row):
    for name in ("publishTime", "createdAt", "sortOrder"):
        try:
            ts = float(row.get(name))
            if ts > 10**11:
                ts /= 1000
            date = datetime.fromtimestamp(ts, timezone.utc)
            if 2000 <= date.year <= 2100:
                return date.strftime("%Y-%m-%d"), int(ts)
        except (ValueError, TypeError, OverflowError, OSError):
            pass
    return "", 0


class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None

class BoostyClient:
    def __init__(self, token="", transport=None):
        self.token = token
        self.transport = transport or self._http_get
        self.opener = request.build_opener(NoRedirect())

    def _http_get(self, path, params):
        url = BASE + path + ("?" + parse.urlencode(params) if params else "")
        headers = {"Accept":"application/json", "User-Agent":"BoostyDownloader/0.4 (local Windows app)",
                   "Origin":"https://boosty.to", "Referer":"https://boosty.to/"}
        if self.token:
            headers["Authorization"] = "Bearer " + self.token
        try:
            with self.opener.open(request.Request(url, headers=headers), timeout=15) as response:
                raw = response.read(12 * 1024 * 1024 + 1)
                if len(raw) > 12 * 1024 * 1024:
                    raise BoostyError("Слишком большой ответ Boosty.")
                return json.loads(raw)
        except error.HTTPError as e:
            code = e.code
            msg = {401:"Токен недействителен или истёк. Подключите аккаунт заново.",
                   403:"Boosty отказал в доступе. Проверьте авторизацию и права.",
                   404:"Автор или ресурс не найден.", 429:"Boosty ограничил частоту запросов. Повторите позже."}.get(code, f"Boosty вернул HTTP {code}.")
            raise BoostyError(msg, code if code in (401,403,404,429) else 502) from None
        except (error.URLError, TimeoutError, OSError):
            raise BoostyError("Не удалось связаться с Boosty. Проверьте интернет и повторите.", 503) from None
        except (json.JSONDecodeError, UnicodeError):
            raise BoostyError("Boosty вернул не JSON. Возможно, API изменился.") from None

    def get(self, path, **params):
        data = self.transport(path, params)
        if not isinstance(data, dict):
            raise BoostyError("Неизвестный формат ответа Boosty.")
        return data

    def current(self):
        data = self.get("user/current")
        if isinstance(data.get("data"), dict):
            data = data["data"]
        if not data.get("id"):
            raise BoostyError("Не удалось определить аккаунт. Проверьте токен.", 401)
        return {"id": str(data["id"]), "name":clean(data.get("name")) or "Аккаунт Boosty"}

    def profile(self, value):
        slug = blog_slug(value)
        data = self.get(f"blog/{slug}")
        if isinstance(data.get("data"), dict):
            data = data["data"]
        if not data.get("blogUrl") and not data.get("title") and not data.get("owner"):
            raise BoostyError("Boosty не вернул данные автора.")
        return author_info(data, slug)

    def subscriptions(self, include_follow=True, check=None):
        if not self.token:
            raise BoostyError("Сначала подключите свой аккаунт Boosty.", 401)
        offset, limit, result, visited = 0, 30, {}, set()
        for _ in range(MAX_PAGES):
            if check: check()
            response = self.get("user/subscriptions", limit=limit, offset=offset, with_follow=str(include_follow).lower())
            rows = response.get("data")
            if not isinstance(rows, list):
                raise BoostyError("Формат списка подписок изменился.")
            if not rows:
                return list(result.values())
            ids = tuple(str(row.get("id") or (row.get("blog") or {}).get("blogUrl")) for row in rows if isinstance(row, dict) and isinstance(row.get("blog"), dict))
            if ids in visited:
                raise BoostyError("Boosty повторяет страницу подписок; импорт остановлен.")
            visited.add(ids)
            for row in rows:
                if not isinstance(row, dict) or not isinstance(row.get("blog"), dict):
                    raise BoostyError("Не удалось распознать автора в списке подписок.")
                level = row.get("subscriptionLevel") or {}
                a = author_info(row["blog"], source="subscription", level=level.get("name") if isinstance(level,dict) else "")
                result[a["slug"]] = a
            offset += len(rows)
            total = response.get("total")
            if isinstance(total,int) and offset >= total:
                return list(result.values())
            if not isinstance(total,int) and len(rows) < limit:
                return list(result.values())
        raise BoostyError("Слишком много страниц подписок. Импорт остановлен без частичного сохранения.")

    def posts(self, slug, check=None):
        """Read only publication metadata, never download or retain media URLs."""
        slug=blog_slug(slug)
        cursor=None
        seen=set()
        result={}
        for _ in range(MAX_PAGES):
            if check: check()
            params={"limit":50,"comments_limit":0,"reply_limit":0,"is_only_allowed":"true"}
            if cursor is not None:
                params["offset"]=cursor
            page=self.get(f"blog/{slug}/post/", **params)
            rows=page.get("data")
            if not isinstance(rows,list):
                raise BoostyError("Формат списка публикаций изменился.")
            for row in rows:
                if not isinstance(row,dict) or row.get("hasAccess") is not True:
                    continue
                pid=row.get("id","")
                if not isinstance(pid,str) or not POST_ID.fullmatch(pid):
                    continue
                blocks=row.get("data") or []
                types={x.get("type") for x in blocks if isinstance(x,dict)}
                kind,emoji=next(((k,e) for t,k,e in [("ok_video","Видео","🎬"),("video","Видео","🎬"),("image","Фото","🖼️"),("audio","Аудио","🎧"),("file","Файл","📎")] if t in types),("Пост","📝"))
                tags=[clean(t.get("title")) for t in (row.get("tags") or []) if isinstance(t,dict)]
                tags=list(dict.fromkeys(t for t in tags if t))
                date,ts=publication_date(row)
                result[pid]={"post_id":pid,"title":clean(row.get("title")) or "Без названия","kind":kind,"emoji":emoji,
                             "category":", ".join(tags)[:300],"tags":tags,"published":date,
                             "published_at":ts,"excerpt":post_excerpt(blocks)}
            meta=page.get("extra") or {}
            if not rows or meta.get("isLast") is True:
                return list(result.values())
            cursor=meta.get("offset")
            if cursor is None:
                if len(rows)<50:
                    return list(result.values())
                raise BoostyError("Boosty не вернул курсор публикаций.")
            cursor=str(cursor)
            if cursor in seen:
                raise BoostyError("Boosty повторяет страницу публикаций.")
            seen.add(cursor)
        raise BoostyError("Слишком много страниц публикаций. Синхронизация остановлена.")

    def accessible_post(self, slug, post_id):
        """Refetch current authorization and current direct URLs for one post."""
        if not self.token:
            raise BoostyError("Подключите аккаунт перед загрузкой.",401)
        slug=blog_slug(slug)
        try:
            post_id=str(uuid.UUID(str(post_id)))
        except (ValueError,TypeError):
            raise BoostyError("Некорректный ID публикации.",400) from None
        row=self.get(f"blog/{slug}/post/{post_id}")
        if isinstance(row.get("data"),dict):
            row=row["data"]
        if row.get("hasAccess") is not True:
            raise BoostyError("У вашей учётной записи нет доступа к этой публикации.",403)
        if str(row.get("id","")).lower()!=post_id.lower():
            raise BoostyError("Boosty вернул неожиданную публикацию.")
        return row
