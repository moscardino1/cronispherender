"""Public full-text current reporting for daily news and practical explainers."""
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from itertools import combinations
import json
from queue import Empty, SimpleQueue
import re
from threading import Thread
from urllib.parse import urlparse

from bs4 import BeautifulSoup
import feedparser
import requests

from tools import entity_cooldown, hot_story_scout
from tools.evening_sources import ROOT, TZ, article_body, article_metadata, plain, read_public

CONFIG = ROOT / "editorial/daily_news.json"
SINGLE_SOURCE_HOSTS = {"www.cnbc.com"}
FORCED_MAX_AGE_HOURS = 48
TOPICS = re.compile(r"\b(?:ai|artificial intelligence|chips?|semiconductors?|nvidia|openai|anthropic|privacy|security|data|computing|software|crypto|bitcoin|ethereum|ether|solana|xrp|stablecoin|defi|token|blockchain|exchange|finance|payments?|technology|robots?|robotaxis|cloud|storage|drives?|ssd|ethernet|cables?|routers?|phones?|smartphones?|devices?|smart glasses|smart tv|google|apple|microsoft|tiktok|gaming|video games?|nintendo|playstation|xbox|cameras?|batter(?:y|ies)|wearables?|science|quantum|space|internet|laptops?|computers?|displays?)\b", re.I)
BUYING_GUIDE_PATH = re.compile(r"(?:^|/)(?:best-[^/]+|gallery)(?:/|$)", re.I)
BUYING_GUIDE_TITLE = re.compile(
    r"\b(?:best|top)\s+\d*\s*\w+\s+(?:for|of)\b|\b(?:we tested|buying guide|gift guide|deal of the day|prime day|black friday|cyber monday|hands-on review)\b", re.I)
NEWS_EVENT = re.compile(
    r"\b(?:launch(?:es|ed)?|unveil(?:s|ed)?|release(?:s|d)?|lawsuit|sues?|outage|breach|vulnerabilit\w*|security issue|security flaw|price (?:change|cut|drop|rise|increase)|raises? prices?|cuts? prices?|changes? (?:\w+ ){0,3}prices?)\b", re.I)


def buying_guide_entry(title, url):
    return bool((BUYING_GUIDE_PATH.search(urlparse(url).path) or BUYING_GUIDE_TITLE.search(title))
                and not NEWS_EVENT.search(title))


class IneligibleReport(ValueError):
    """A parsed report falls outside the existing source policy."""


class NoEligibleSourcePair(RuntimeError):
    """The requested source pair is unavailable in the collected reports."""


def max_age_hours(edition, day):
    target = date.fromisoformat(day) if isinstance(day, str) else day
    return 48 if edition in {'tech_files', 'tech_backup'} or target.weekday() >= 5 else 24


def validate_report(source, day, *, now=None, allow_previous_day=False):
    now = now or datetime.now(timezone.utc)
    target = date.fromisoformat(day)
    edition = source.get("edition")
    if edition not in {"daily_news", "tech_files", "tech_backup"}:
        raise IneligibleReport("Unsupported current-report edition")
    stamp = datetime.fromisoformat(source["published_at"])
    hours = 48 if (edition in {"tech_files", "tech_backup"} or target.weekday() >= 5
                   or (allow_previous_day and edition == "daily_news")) else 24
    if edition == 'daily_news' and source.get('breaking_window') is True:
        hours = 48
    forced = source.get("forced") is True
    if forced:
        hours = max(hours, FORCED_MAX_AGE_HOURS)
    if stamp.tzinfo is None or stamp > now or not timedelta(0) <= now - stamp <= timedelta(hours=hours):
        raise IneligibleReport("Current report is stale or from the future")
    if target != now.astimezone(TZ).date() or stamp.astimezone(TZ).date() > target:
        raise IneligibleReport("Current reports require today's publication date")
    if (allow_previous_day and stamp.astimezone(TZ).date() not in
            {target, target - timedelta(days=1)}):
        raise IneligibleReport("Report is not from today or the allowed previous day")
    feeds = json.loads(CONFIG.read_text())["feeds"]
    approved = next((f for f in feeds if f["newsroom"] == source.get("newsroom")
                     and f["host"] == urlparse(source["url"]).hostname), None)
    if (not approved or source.get("publisher") != approved["newsroom"]
            or not source.get("author") or len(source.get("text", "")) < 800
            or (not forced and not TOPICS.search(source["title"] + " " + source["text"][:1500]))):
        raise IneligibleReport("Need an attributed full-text report from an approved technology newsroom")
    return source


def _stamp(entry):
    raw = entry.get("published") or entry.get("updated") or ""
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return parsedate_to_datetime(raw)


def article_author(raw):
    soup = BeautifulSoup(raw, "html.parser")
    def clean(name):
        prefix, separator, author = name.partition(" / ")
        return author if separator and prefix in APPROVED_HOSTS().values() else name

    for meta in soup.select('meta[name="author"][content]'):
        name = plain(meta["content"])
        if name:
            return clean(name)
    for node in soup.select('script[type="application/ld+json"]'):
        try:
            for article in article_metadata(json.loads(node.get_text())):
                authors = article.get("author")
                if not isinstance(authors, list):
                    authors = [authors]
                names = []
                for author in authors:
                    name = author.get("name") if isinstance(author, dict) else author
                    if isinstance(name, str) and (name := plain(name)):
                        names.append(name)
                if names:
                    return ", ".join(clean(name) for name in names)
        except (ValueError, TypeError, RecursionError):
            continue
    return ""


def APPROVED_HOSTS():
    return {feed["host"]: feed["newsroom"] for feed in json.loads(CONFIG.read_text())["feeds"]}


def normalize_source_url(url):
    parsed = urlparse(url)
    return parsed._replace(netloc=parsed.netloc.lower().removesuffix(":443"),
                           path=parsed.path.rstrip("/"), fragment="").geturl()


def parse_source_urls(raw, *, single_source=False):
    hosts = APPROVED_HOSTS()
    urls = {}
    for url in re.split(r"[,\s]+", raw.strip()):
        if not url:
            continue
        try:
            parsed = urlparse(url)
            port = parsed.port
        except ValueError as exc:
            raise ValueError(f"Invalid forced story URL {url}: {exc}") from exc
        if single_source and parsed.hostname not in SINGLE_SOURCE_HOSTS:
            raise ValueError(f"Single-source stories are limited to {', '.join(sorted(SINGLE_SOURCE_HOSTS))}; got {parsed.hostname}")
        if parsed.hostname not in hosts:
            raise ValueError(f"Unapproved newsroom host {parsed.hostname}; approved: {', '.join(sorted(hosts))}")
        if parsed.scheme != "https" or parsed.username is not None or parsed.password is not None or port not in {None, 443}:
            raise ValueError(f"Forced story URL for {parsed.hostname} must use HTTPS without userinfo on port 443")
        urls.setdefault(normalize_source_url(url), url)
    if single_source and not 1 <= len(urls) <= 3:
        raise ValueError("Single-source story needs 1 to 3 URLs")
    if not single_source and not 2 <= len(urls) <= 4:
        raise ValueError("Forced story needs 2 to 4 article URLs")
    return list(urls.values())


def article_published_at(raw):
    soup = BeautifulSoup(raw, "html.parser")
    values = []
    for selector in ('meta[property="article:published_time"]', 'meta[name="article:published_time"]',
                     'meta[itemprop="datePublished"]'):
        node = soup.select_one(selector + "[content]")
        if node and node["content"].strip():
            values.append(node["content"].strip())
    for node in soup.select('script[type="application/ld+json"]'):
        try:
            values.extend(item["datePublished"] for item in article_metadata(json.loads(node.get_text()))
                          if item.get("datePublished"))
        except (ValueError, TypeError, RecursionError):
            continue
    if node := soup.select_one("time[datetime]"):
        values.append(node["datetime"].strip())
    message = "Article has no timezone-aware publication time"
    for value in values:
        try:
            stamp = datetime.fromisoformat(value.replace("Z", "+00:00")) if isinstance(value, str) else None
        except ValueError:
            continue
        if stamp is not None and stamp.utcoffset() is not None:
            return stamp.isoformat()
    raise ValueError(message)


def article_title(raw):
    soup = BeautifulSoup(raw, "html.parser")
    meta = soup.select_one('meta[property="og:title"][content]')
    title = plain(meta["content"]) if meta else ""
    if not title and soup.title:
        title = plain(str(soup.title))
    if not title:
        raise ValueError("Article has no title")
    return title


def collect_explicit_reports(urls, day, *, now=None, previous_reel="", excluded_urls=(), recent_stories=(), single_source=False):
    now = now or datetime.now(timezone.utc)
    hosts = APPROVED_HOSTS()
    candidates = []
    for url in urls:
        try:
            host = urlparse(url).hostname
            if single_source and host not in SINGLE_SOURCE_HOSTS:
                raise ValueError(f"Single-source stories are limited to {', '.join(sorted(SINGLE_SOURCE_HOSTS))}; got {host}")
            newsroom = hosts[host]
            raw = read_public(url, same_host=True)
            body = article_body(raw)
            source = {"title": article_title(raw), "url": url, "newsroom": newsroom, "publisher": newsroom,
                      "author": article_author(raw), "published_at": article_published_at(raw),
                      "retrieved_at": now.isoformat(), "edition": "daily_news", "text": body, "forced": True}
            candidates.append(validate_report(source, day, now=now))
        except (ValueError, TypeError, KeyError, requests.RequestException) as exc:
            raise ValueError(f"Forced story rejected {url}: {exc}") from exc
    if single_source:
        if not 1 <= len(candidates) <= 3:
            raise ValueError("Single-source story needs 1 to 3 URLs")
        excluded = set(excluded_urls)
        anchor = candidates[0]
        for source in candidates:
            url = source["url"]
            if url in excluded or repeated_story(source, recent_stories):
                raise ValueError(f"Forced story rejected {url}: excluded URL or recently covered development")
            if source is not anchor and not shared_development_words(anchor, source):
                raise ValueError(f"Forced story rejected {url}: does not share a headline subject with the first URL")
        return [{**source, "id": f"s{i}", "single_source": True} for i, source in enumerate(candidates)]
    return select_reports(candidates, previous_reel=previous_reel, excluded_urls=excluded_urls,
                          recent_stories=recent_stories, now=now, heat=())


def collect_fresh_reports(day, edition, *, now=None, previous_reel="", excluded_urls=(), recent_stories=(), heat=None,
                          pair_validator=None, fallback_pair_validator=None, allow_single_source=False,
                          prefer_corroborated=False, rng=None):
    now = now or datetime.now(timezone.utc)
    excluded_urls = set(excluded_urls)
    config = json.loads(CONFIG.read_text())
    scout_results = None
    if edition != "daily_news":
        heat = []
    elif heat is None:
        # Scout in parallel with the newsroom reads. Ranking never waits for it.
        scout_results = SimpleQueue()
        try:
            Thread(target=lambda: scout_results.put(hot_story_scout.collect(now=now)), daemon=True).start()
        except RuntimeError as exc:
            print(f"::warning::Hot-story scout: background collection unavailable ({type(exc).__name__})", flush=True)
    candidates, diagnostics, catalog = [], [], []
    for feed in config["feeds"]:
        if "editions" in feed and edition not in feed["editions"]:
            continue
        try:
            entries = feedparser.parse(read_public(feed["url"])).entries
        except (requests.RequestException, ValueError) as exc:
            diagnostics.append(feed["newsroom"] + ": " + type(exc).__name__)
            continue
        for entry in entries[:30]:
            try:
                sponsored = entry.get("metadata_sponsored")
                if sponsored and sponsored != "false":
                    continue
                stamp = _stamp(entry)
                hours = 48 if edition == "daily_news" else max_age_hours(edition, day)
                if stamp.tzinfo is None or not timedelta(0) <= now - stamp <= timedelta(hours=hours):
                    continue
                if urlparse(entry.get("link", "")).hostname != feed["host"]:
                    continue
                if edition == "daily_news" and config.get("exclude_buying_guides") and buying_guide_entry(
                        entry.get("title", ""), entry.get("link", "")):
                    print(f"Buying guide: skipping product roundup: {plain(entry['title'])}", flush=True)
                    continue
                if not TOPICS.search(entry.get("title", "")):
                    continue
                source = {"title": plain(entry["title"]), "url": entry["link"], "newsroom": feed["newsroom"],
                          "publisher": feed["newsroom"], "author": plain(entry.get("author", "")),
                          "published_at": stamp.isoformat(), "retrieved_at": now.isoformat(),
                          "edition": edition}
                if source["url"] not in excluded_urls and not repeated_story(source, recent_stories):
                    catalog.append(source)
                elif repeated_story(source, recent_stories):
                    print(f"Story cooldown: skipping previously covered development: {source['title']}", flush=True)
            except (ValueError, TypeError, KeyError, requests.RequestException) as exc:
                diagnostics.append(feed["newsroom"] + ": " + type(exc).__name__)
    if edition == 'daily_news' and date.fromisoformat(day).weekday() < 5 and fallback_pair_validator is None:
        owners = {'Engadget': 'yahoo', 'TechCrunch': 'regent'}
        retained = []
        for item in catalog:
            if now - datetime.fromisoformat(item['published_at']) <= timedelta(hours=24):
                retained.append(item)
                continue
            covered = {owners.get(item['newsroom'], item['newsroom'])}
            covered.update(owners.get(other['newsroom'], other['newsroom']) for other in catalog
                           if other is not item and shared_development_words(item, other))
            if len(covered) >= 3:
                retained.append({**item, 'breaking_window': True})
        catalog = retained
    # Rank cheap feed metadata before spending the same bounded article-fetch
    # budget. Corroborating coverage is often below the five newest articles.
    def corroboration(source):
        overlap = max((len(shared_development_words(source, other))
                       for other in catalog if other["newsroom"] != source["newsroom"]), default=0)
        return overlap - 100 * (source["url"] in excluded_urls)
    for feed in config["feeds"]:
        if "editions" in feed and edition not in feed["editions"]:
            continue
        entries = sorted((s for s in catalog if s["newsroom"] == feed["newsroom"]), key=corroboration, reverse=True)
        for source in entries[:config["max_articles_per_feed"]]:
            try:
                raw = read_public(source["url"])
                body = article_body(raw)
                if not source["author"] and feed.get("author_from_page"):
                    source["author"] = article_author(raw)
                candidates.append(validate_report({**source, "text": body}, day, now=now,
                                                  allow_previous_day=fallback_pair_validator is not None))
            except (ValueError, TypeError, KeyError, requests.RequestException) as exc:
                diagnostics.append(feed["newsroom"] + ": " + type(exc).__name__)
    if scout_results is not None:
        try:
            heat = scout_results.get_nowait()
        except Empty:
            heat = []
    options = dict(previous_reel=previous_reel, excluded_urls=excluded_urls,
                   diagnostics=diagnostics, recent_stories=recent_stories, now=now, heat=heat,
                   allow_single_source=allow_single_source,
                   randomize_developments=(allow_single_source and not prefer_corroborated
                                           and day == "2026-12-24"), rng=rng)
    if fallback_pair_validator is not None:
        today = date.fromisoformat(day)
        counts = {stamp: sum(datetime.fromisoformat(source["published_at"]).astimezone(TZ).date() == stamp
                             for source in candidates)
                  for stamp in (today, today - timedelta(days=1))}
        print(f"Fresh Hot source pool: today={counts[today]} yesterday={counts[today - timedelta(days=1)]} "
              f"report_failures={len(diagnostics)}", flush=True)
    try:
        return select_reports(candidates, pair_validator=pair_validator, **options)
    except NoEligibleSourcePair:
        if fallback_pair_validator is None:
            raise
    print(f"Selection: no eligible Toronto-today report; checking {day} previous-day fallback", flush=True)
    selected = select_reports(candidates, pair_validator=fallback_pair_validator, **options)
    print("Selection: previous-day report=" + " / ".join(source["title"] for source in selected), flush=True)
    return selected


def ignored_words():
    ignored = {"about", "after", "their", "there", "which", "would", "could", "first", "today", "company", "technology", "with", "from", "have", "this", "that", "will", "more", "says",
               "your", "what", "when", "where", "here", "than", "them", "they", "into", "just", "only", "also", "some", "over", "latest", "last", "said", "users",
               "without", "while", "before", "between", "through", "under", "until", "being", "been", "does", "doing", "make", "made", "makes", "give", "gives", "take", "takes", "want", "wants", "need", "needs", "back", "most", "much", "many", "still", "every", "each", "other", "another", "might", "should", "these", "those", "such", "both", "using", "used", "find", "found", "finds", "keep", "keeps", "even", "like", "help", "helps", "going", "gets", "getting", "trying", "tries", "tried"}
    ignored.update({"problem", "problems", "major", "whole", "industry", "aware", "report", "reports",
                    "reporting", "warn", "warns", "warning", "issue", "issues", "latest", "really",
                    "the", "and", "for", "you", "but", "not", "its", "how", "why", "who", "our", "out",
                    "new", "now", "can", "are", "was", "has", "had", "his", "her", "she", "him", "get",
                    "got", "let", "all", "any", "off", "too", "see", "say", "set", "big", "top", "one",
                    "two", "own", "old", "yet", "way", "may", "per", "via", "use", "run", "day", "end"})
    # A manufacturer alone does not join two developments (for example a
    # touchscreen MacBook rumour and an AirTag battery guide). Retain product
    # names and event/mechanism words as the corroborating headline subject.
    ignored.update({"apple", "google", "microsoft", "amazon", "meta", "samsung"})
    ignored.update({"data", "center", "centers", "centre", "centres"})
    # DoorDash ordering and Zest reservations shared only "AI agents" in the
    # October 31 failure. A category is not corroboration of the same event.
    ignored.update({"agent", "agents", "model", "models", "artificial", "intelligence"})
    # Two articles about gaming are not automatically about the same event:
    # Zelda/GTA industry analysis and Claude's game-copying restrictions share
    # only the generic phrase "video games".
    ignored.update({"video", "videos", "game", "games", "gaming"})
    ignored.update({"ceo", "founder", "chief", "executive", "president", "boss"})
    return ignored


def headline_words(source):
    ignored = ignored_words()
    return {word[:-1] if word.endswith("s") and not word.endswith("ss") else word
            for word in re.findall(r"[a-z]{3,}", source["title"].lower()) if word not in ignored}


def shared_development_words(a, b):
    """A quoted person's name alone cannot join two different developments."""
    names = set()
    attribution = r"says|said|warns|warned|claims|claimed|tells|told|calls|called|argues|argued"
    name = r"[A-Z][a-z]+(?:\s+[A-Z][a-z]+){1,2}"
    for source in (a, b):
        for match in re.finditer(rf"\b({name})(?:['’]s)?\s+(?i:{attribution})\b", source["title"]):
            names.update(headline_words({"title": match[1]}))
        for match in re.finditer(rf"\b(?i:CEO|founder|chief|president)\s+({name})\b", source["title"]):
            names.update(headline_words({"title": match[1]}))
    return (headline_words(a) & headline_words(b)) - names


def story_words(text):
    """Conservative event terms, with a few common news paraphrases normalized."""
    aliases = {"chinese": "china", "jensen": "nvidia", "huang": "nvidia",
               "reinstated": "return", "reinstatement": "return", "comeback": "return",
               "spying": "espionage", "spy": "espionage", "spie": "espionage",
               "surveillance": "espionage", "espionage": "espionage"}
    brands = {"apple", "google", "microsoft", "amazon", "meta", "samsung"}
    ignored = ignored_words() - brands
    words = {word[:-1] if word.endswith("s") and not word.endswith("ss") else word
             for word in re.findall(r"[a-z]{3,}", str(text).lower()) if word not in ignored}
    return {aliases.get(word, word) for word in words}


def repeated_story(source, recent_stories):
    """Block a high-confidence repeat of an event, not a shared company alone."""
    words = story_words(source.get("title", ""))
    entities = {"nvidia", "china", "apple", "google", "microsoft", "amazon", "meta", "samsung",
                "ceo", "chief", "executive", "boss", "discus", "discusse", "respond", "response",
                "accuse", "claim", "allegation"}
    for story in recent_stories:
        if source.get("url") and source["url"] in story.get("editorial_sources", []):
            return True
        for previous in (story.get("title", ""), re.split(r"[.!?]", story.get("narration", ""))[0]):
            shared = words & story_words(previous)
            # Alias collapse turns Jensen/Huang/Nvidia into one identity. Two
            # independent headlines about that CEO's return then share only
            # identity + event, which must not evade the three-token heuristic.
            if ({"nvidia", "return"} <= shared
                    and all(re.search(r"\b(?:ceo|jensen|huang)\b", title, re.I)
                            for title in (source.get("title", ""), previous))):
                return True
            if len(shared) >= 3 and len(shared - entities) >= 1 and len(shared & entities) >= 1:
                return True
            if len(shared) >= 4 and len(shared - entities) >= 3:
                return True
    return False


RECENCY_MAX_POINTS = 30
COVERAGE_POINTS = 40
COVERAGE_CAP = 3
CONFLICT_BOOST_POINTS = 80
CONFLICT_TERMS = re.compile(
    r"\b(?:sue|sues|sued|lawsuit|contradict|contradicted|accuse|accused|accuses|fired|ousted|"
    r"resign|resigns|resigned|subpoena|subpoenaed|investigation|investigates|probe|fined|banned|bans|"
    r"blocks|blocked|revoked|clash|feud|denies|denied|rejects|slams|testified|testimony|antitrust|"
    r"sanction|sanctions|sanctioned|charges|charged|alleges|alleged)\b",
    re.I,
)
CONFLICT_NAME_STOP = {"the", "a", "an", "ai", "new", "how", "why", "what", "after", "before", "over", "says", "will"}


def conflict_story(source):
    title = source["title"]
    if not CONFLICT_TERMS.search(title + " " + source["text"][:600]):
        return False
    words = re.findall(r"[^\W\d_]+", title)
    # Mid-title capitalization or a brand with internal capitals can identify
    # a named actor. Ordinary capitalization of the first word cannot.
    return any(word[0].isupper() and word.casefold() not in CONFLICT_NAME_STOP
               and (index > 0 or any(letter.isupper() for letter in word[1:]))
               for index, word in enumerate(words))


def _numbered_pair(pair):
    return [{**source, "id": f"s{i}"} for i, source in enumerate(pair)]


def select_reports(candidates, *, previous_reel="", excluded_urls=(), diagnostics=(), recent_stories=(), now=None, heat=(),
                   pair_validator=None, allow_single_source=False, randomize_developments=False, rng=None):
    # Keep publisher identity explicit; TechCrunch moved from Yahoo to Regent
    # in March 2025. Reprints from one newsroom never count twice.
    excluded_urls = set(excluded_urls)
    now = now or datetime.now(timezone.utc)
    candidates = [s for s in candidates if s["url"] not in excluded_urls and not repeated_story(s, recent_stories)]
    owners = {"Engadget": "yahoo", "TechCrunch": "regent"}
    pairs = [(a, b) for a, b in combinations(candidates, 2)
             if owners.get(a["newsroom"], a["newsroom"]) != owners.get(b["newsroom"], b["newsroom"])]
    has_independent_pair = bool(pairs)
    # Shared headline terms are the existing minimum for all callers.
    pairs = [(a, b) for a, b in pairs if shared_development_words(a, b)]
    if pair_validator is not None:
        pairs = [pair for pair in pairs if pair_validator(_numbered_pair(pair))]
        # Preserve the existing collection error if feed/article failures
        # prevent us from assembling even two independent reports.
        if not pairs and (has_independent_pair or not diagnostics) and not allow_single_source:
            raise NoEligibleSourcePair("No eligible pair in the collected reports")
    decisions = [(source, entity_cooldown.entity_cooled(source, recent_stories, now)
                  if source.get("edition") != "tech_backup" else (False, "")) for source in candidates]
    fresh = [source for source, (blocked, _) in decisions if not blocked]
    for source, (blocked, reason) in decisions:
        if blocked:
            print(f"Entity cooldown: skipping {source['title']} ({reason})", flush=True)
    cooled_count = len(candidates) - len(fresh)
    ignored = ignored_words()
    pre_cooldown_candidates, pre_cooldown_pairs = candidates, pairs
    if cooled_count:
        fresh_ids = {id(source) for source in fresh}
        fresh_pairs = [(a, b) for a, b in pairs if id(a) in fresh_ids and id(b) in fresh_ids]
        if fresh_pairs:
            candidates, pairs = fresh, fresh_pairs
        else:
            print("Entity cooldown relaxed: not enough fresh candidates; keeping all", flush=True)
    print(f"Entity cooldown: {cooled_count} of {len(decisions)} candidates cooled "
          f"({entity_cooldown.COOLDOWN_HOURS}h)", flush=True)
    if not has_independent_pair and not allow_single_source:
        raise RuntimeError("Need two independent current full-text reports: " + "; ".join(diagnostics[-4:]))
    if not pairs:
        if not allow_single_source:
            raise RuntimeError("Need two independent reports sharing a concrete headline subject; "
                               "refusing to combine unrelated stories")
        from tools.story_claims import development, same_development
        pool = [source for source in (fresh or candidates) if not source.get("breaking_window")]
        groups = []
        for source in pool:
            identity = development([source])
            group = next((items for items in groups
                          if any(same_development(identity, development([other])) for other in items)), None)
            if group is None:
                groups.append([source])
            else:
                group.append(source)
        representatives = [max(group, key=lambda s: (s.get("published_at", ""), s["url"])) for group in groups]
        if pair_validator is not None:
            representatives = [source for source in representatives if pair_validator(_numbered_pair([source]))]
        if not representatives:
            raise NoEligibleSourcePair("No eligible single-report development in the collected reports")
        if randomize_developments:
            import random
            (rng or random.SystemRandom()).shuffle(representatives)
            source = representatives[0]
        else:
            source = max(representatives, key=lambda s: (
                hot_story_scout.heat_points(s, heat), s.get("published_at", ""), s["url"]))
        print(f"Selection: single approved report={source['title']}", flush=True)
        return [{**source, "id": "s0", "automatic_single_source": True}]
    def conflict_count(pair):
        if CONFLICT_BOOST_POINTS and all(s.get("edition") == "daily_news" and s.get("forced") is not True for s in pair):
            return sum(conflict_story(s) for s in pair)
        return None

    def words(source):
        return set(re.findall(r"[a-z]{4,}", (source["title"] + " " + source["text"][:1200]).lower())) - ignored
    # Prefer a shared concrete development, rather than asking the writer to
    # manufacture a link between two unrelated headlines.
    themes = [r"privacy|tracking|microphone|consent|surveillance", r"cyber|hack|breach|vulnerabilit",
              r"chip|semiconductor|processor|gpu", r"router|ethernet|network|wi-fi",
              r"robot|autonomous|self-driving", r"storage|hard drive|ssd", r"payment|bitcoin|crypto"]
    def themes_for(source):
        text = source["title"] + " " + source["text"][:900]
        return {i for i, pattern in enumerate(themes) if re.search(pattern, text, re.I)}
    def score(pair):
        a, b = pair
        overlap = len(words(a) & words(b)) + 20 * len(themes_for(a) & themes_for(b))
        # Shared body vocabulary ("AI", access, security) can join unrelated
        # events. Prefer independent coverage naming the same headline subject.
        overlap += 50 * len(shared_development_words(a, b))
        used = set(re.findall(r"[a-z]{4,}", previous_reel.lower())) - ignored
        repeated = len((words(a) | words(b)) & used)
        recency = 0.0
        for source in pair:
            try:
                stamp = datetime.fromisoformat(source['published_at'])
                age = (now - stamp).total_seconds() / 3600
                if stamp.utcoffset() is not None and age >= 0:
                    recency += RECENCY_MAX_POINTS * max(0, 1 - age / max_age_hours(source.get('edition'), now.astimezone(TZ).date()))
            except (KeyError, ValueError, TypeError, OverflowError):
                pass
        pair_owners = {owners.get(s['newsroom'], s['newsroom']) for s in pair}
        coverage = {owners.get(s['newsroom'], s['newsroom']) for s in candidates
                    if owners.get(s['newsroom'], s['newsroom']) not in pair_owners
                    and (shared_development_words(s, a) or shared_development_words(s, b))}
        return (overlap - 3 * repeated - 100 * sum(s["url"] in excluded_urls for s in pair)
                + recency + COVERAGE_POINTS * min(COVERAGE_CAP, len(coverage))
                + sum(hot_story_scout.heat_points(s, heat) for s in pair)
                + CONFLICT_BOOST_POINTS * (conflict_count(pair) or 0))
    if randomize_developments:
        import random
        from tools.story_claims import development, same_development
        options, identities = [], []
        for candidate_pair in sorted(pairs, key=score, reverse=True):
            identity = development(candidate_pair)
            if any(same_development(identity, existing) for existing in identities):
                continue
            identities.append(identity)
            options.append(candidate_pair)
        if allow_single_source:
            for source in candidates:
                if source.get("breaking_window"):
                    continue
                identity = development([source])
                if any(same_development(identity, existing) for existing in identities):
                    continue
                singleton = [{**source, "automatic_single_source": True}]
                if pair_validator is None or pair_validator(_numbered_pair(singleton)):
                    identities.append(identity)
                    options.append(singleton)
        if options:
            (rng or random.SystemRandom()).shuffle(options)
            choice = options[0]
            if len(choice) == 1:
                print(f"Selection: randomized single report={choice[0]['title']}", flush=True)
                return [{**choice[0], "id": "s0", "automatic_single_source": True}]
            print(f"Selection: randomized development={choice[0]['title']}", flush=True)
            return _numbered_pair(choice)
    pair = max(pairs, key=score)
    matched = conflict_count(pair)
    if matched is not None:
        print(f"Conflict boost: {matched} of 2 selected sources matched ({CONFLICT_BOOST_POINTS} pts each)", flush=True)
    # Rank the original viable pairs for comparison only, using the
    # pre-cooldown coverage pool. The selection above remains authoritative.
    candidates = pre_cooldown_candidates
    cooled_ids = {id(source) for source, (blocked, _) in decisions if blocked}
    top = {}
    for a, b in sorted(pre_cooldown_pairs, key=score, reverse=True):
        for source in (a, b):
            title = " ".join(source["title"].split())
            top.setdefault(title, "yes" if id(source) in cooled_ids else "no")
            if len(top) >= 5:
                break
        if len(top) >= 5:
            break
    chosen = " ".join(pair[0]["title"].split())
    print(f"Selection: chosen={chosen} | top5=" + ", ".join(f"{title}(cooled={status})" for title, status in top.items()), flush=True)
    return _numbered_pair(pair)
