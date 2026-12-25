"""Kök planların sohbet araçları tek yerde: şema (11), katalog (03), kişi yönetimi (01), bilgi tabanı ve
toplantı eylemleri (06), abonelik ve eylem bağlantısı (07), kişi künyesi (04).

Araç sunumu `platform/policy.allowed_tools` ile süzülür (admin araçları, enjeksiyon şüphesi, kapsam).
"""
from dataclasses import dataclass, field

from nora.modules.administration.people_store import PeopleStore, make_scope_resolver
from nora.modules.catalog.catalog import CatalogStore
from nora.modules.catalog.schema_store import SchemaStore
from nora.modules.knowledge.kb_store import KnowledgeBaseStore
from nora.modules.knowledge.meeting_decisions import MeetingStore
from nora.modules.knowledge.org_facts import OrgFactStore
from nora.modules.notifications.subscriptions import SubscriptionStore, build_action_link
from nora.modules.reports.project_sources import ProjectSourceStore
from nora.platform import policy

ROOT_TOOLS = {"schema_lookup", "catalog_lineage", "admin_people_update", "knowledge_search", "meeting_items",
              "report_subscription", "action_link", "person_profile", "admin_org_fact"}

ROOT_PROMPT = (
    "# Şema, katalog, bilgi tabanı ve abonelik\n"
    "- Bir verinin sistemde nereden geldiği, neyle ilişkili olduğu, kopya mı asıl mı → catalog_lineage. "
    "Kaynağın sistem şemasındaki yeri → schema_lookup; şema admin'in verdiği sezgisel referanstır, cevapta "
    "'şemaya göre' de ve ölçülmüş ilişkiyle (relatedSources) karıştırma.\n"
    "- Süreç, karar, 'nasıl yapılır', yönerge soruları → knowledge_search. Cevabı yalnızca dönen parçalardan "
    "kur ve [1] biçiminde kaynak göster. 'eski yönerge' etiketli parça eski olabilir: öyle belirt; veriyle "
    "çelişirse veri esastır. E-tablolardaki Yönerge sekmelerini tek başına doğru kabul etme.\n"
    "- find_registered_sources sonucunda queryRecipes varsa ve soru bir tarife benziyorsa o tarifin aracını ve "
    "parametrelerini aynen kullan (gece doğrulanmıştır); gerekirse yalnızca filtre değerini ya da dönemi soruya uyarla.\n"
    "- Toplantı kararları/açık eylemler → meeting_items.\n"
    "- 'X formu/ekranı nerede', 'talep açmak istiyorum' → action_link; formu sen göndermezsin, kullanıcı gönderir.\n"
    "- Rapor aboneliği (her sabah gönder, aboneliklerim, durdur) → report_subscription.\n"
    "- Kişi künyesi (puantaj/izin özeti) → person_profile; maaş ve T.C. hiçbir zaman verilmez.\n"
)
ADMIN_ROOT_PROMPT = (
    "- Admin kullanıcı tanıtır, yetki verir/alır, alışkanlık söyler ('Ahmet'e Isparta kasa yetkisi ver', "
    "'Mehmet'in finans yetkisini al') → admin_people_update ile değişiklik listesi gönder. Araç belirsizlikte "
    "uygulamaz ve soru döner; soruyu admin'e aynen ilet. Uygulanınca özet ve geri alma kimliğini yaz. "
    "'geri al <kimlik>' → admin_people_update(undoBatchId).\n"
    "- Admin herkesin bilmesi gereken genel bir bilgi verirse (erişim adresi, birimlerin görevi, kurum kuralı, "
    "'bunu bil', 'kullanıcılara şöyle söyle') → admin_org_fact(action=add, text, key) ile kaydet; key konuyu "
    "anlatan kısa addır (ör. erisim_adresi) ve aynı key eski bilginin yerine geçer. Kaydetmeden 'kaydettim', "
    "'kayıt altına alıyorum', 'not ettim' deme; araç sonucu saved=true dönmediyse kaydedilmedi de. Kişiye özel "
    "bilgi admin_people_update'e, tabloya özel bilgi kaynak notuna aittir.\n"
)
PROFILE_SENSITIVE = ("maas", "maaş", "ucret", "tc", "kimlik", "iban", "telefon")


@dataclass
class RootContext:
    db_path: object
    registry: object
    gas: object
    admin: bool
    user: dict | None
    puantaj_source_id: object = None
    trace: list = field(default_factory=list)


def root_declarations(types, *, admin: bool) -> list:
    def declaration(name, description, properties, required=None):
        return types.FunctionDeclaration(name=name, description=description, parameters={
            "type": "object", "properties": properties, **({"required": required} if required else {})})

    items = [
        declaration("schema_lookup", "Admin'in verdiği sistem şemasında terimle düğüm, grup ve kenarları bulur "
                    "(sezgisel referans).", {"term": {"type": "string"}}, ["term"]),
        declaration("catalog_lineage", "Kayıtlı bir kaynağın soy ağacı: yukarı akış (içe aktarım, şema), aşağı akış, "
                    "ortak anahtarla ilişkili kaynaklar, sekme türleri, paylaşılmamış halkalar.",
                    {"source": {"type": "string", "description": "Kayıtlı kaynak adı ya da ID"}}, ["source"]),
        declaration("knowledge_search", "Paylaşılan belgeler ve metin sekmelerinde (toplantı notları, yönergeler) "
                    "kaynaklı arama; en iyi 5 parça, güven etiketi ve tarihle.",
                    {"query": {"type": "string"}}, ["query"]),
        declaration("meeting_items", "Toplantı notlarından çıkarılmış karar ve eylemler.",
                    {"status": {"type": "string", "enum": ["açık", "tamamlandı", "gecikmiş"]}}),
        declaration("report_subscription", "Kullanıcının gece denetimi aboneliği: abone ol, listele, durdur. "
                    "Kişi başına günde en çok bir özet e-postası.",
                    {"action": {"type": "string", "enum": ["subscribe", "list", "unsubscribe"]},
                     "checkId": {"type": "string"}, "project": {"type": "string"},
                     "cadence": {"type": "string", "enum": ["daily", "weekly"]}}, ["action"]),
        declaration("action_link", "Admin'in tanımladığı form/ekran bağlantısını bulur; Google Forms ise alanları "
                    "ön doldurur. Serbest URL üretmez, kaydı kendisi yapmaz.",
                    {"query": {"type": "string"}, "values": {"type": "object", "description": "{alan adı: değer}"}},
                    ["query"]),
        declaration("person_profile", "Kişi künyesi: kişi defteri unvan/departman ve bu ayın puantaj özeti "
                    "(yalnızca yetki kapsamındaki projede; maaş ve T.C. dönmez).",
                    {"person": {"type": "string"}, "project": {"type": "string"}}, ["person"]),
    ]
    if admin:
        items.append(declaration(
            "admin_people_update",
            "Yalnızca admin: kullanıcı ve yetki değişiklik listesini uygular ya da bir değişiklik grubunu geri alır. "
            "op: ekle (person, email?, title?, devices?, status?) | guncelle (person, field: email|title|status|name, "
            "value) | yetki_ver / yetki_al (person, value: kayıtlı kaynak adı, proje ya da alan: finans, ik, "
            "satinalma, kasa, puantaj, envanter, hakedis, isg) | not_ekle (person, value: alışkanlık) | "
            "pasiflestir (person) | cihaz_ekle (person, value: IP).",
            {"changes": {"type": "array", "items": {"type": "object", "properties": {
                "op": {"type": "string"}, "person": {"type": "string"}, "field": {"type": "string"},
                "value": {"type": "string"}, "email": {"type": "string"}, "title": {"type": "string"},
                "status": {"type": "string"}, "devices": {"type": "array", "items": {"type": "string"}}},
                "required": ["op", "person"]}},
             "undoBatchId": {"type": "string"}},
        ))
        items.append(declaration(
            "admin_org_fact",
            "Yalnızca admin: tüm kullanıcıların sohbetinde geçerli genel kurum bilgisini kaydeder (add), listeler "
            "(list) ya da kaldırır (retire). Kayıt herkesin sistem talimatına girer.",
            {"action": {"type": "string", "enum": ["add", "list", "retire"]},
             "text": {"type": "string", "description": "Tek cümlelik bilgi, en çok 300 karakter"},
             "key": {"type": "string", "description": "Konu anahtarı; aynı anahtar eski bilginin yerine geçer"},
             "factId": {"type": "integer"}},
            ["action"],
        ))
    return items


def _source_names(registry) -> dict[str, str]:
    return {sheet["spreadsheetId"]: sheet["displayName"] for sheet in registry.list_sheets(limit=500)}


def _resolve_source(registry, text: str) -> dict | None:
    sheet = registry.resolve_sheet(text)
    if sheet:
        return sheet
    matches = registry.search_sheets(text, 2)
    return matches[0] if len(matches) == 1 else None


def _projects_of(db_path, spreadsheet_id: str) -> set[str]:
    return {row["project"] for row in ProjectSourceStore(db_path).rows() if row["spreadsheetId"] == spreadsheet_id}


async def handle_root_tool(name: str, args: dict, ctx: RootContext) -> dict:
    registry, db_path = ctx.registry, ctx.db_path
    if name == "schema_lookup":
        store = SchemaStore(db_path)
        store.ensure_seed()
        return store.lookup(str(args.get("term") or ""))
    if name == "catalog_lineage":
        sheet = _resolve_source(registry, str(args.get("source") or ""))
        if not sheet:
            return {"error": "Kaynak kayıtlı kaynaklarda tek olarak bulunamadı; önce find_registered_sources kullan."}
        if not policy.source_visible(ctx.user, admin=ctx.admin, spreadsheet_id=sheet["spreadsheetId"],
                                     projects=_projects_of(db_path, sheet["spreadsheetId"]),
                                     text=f"{sheet['displayName']} {sheet.get('businessUnit') or ''}"):
            return {"error": "Bu kaynak yetki kapsamınızda değil."}
        names = _source_names(registry)
        result = CatalogStore(db_path).lineage(sheet["spreadsheetId"], names)
        result.update(SchemaStore(db_path).source_context(sheet["spreadsheetId"]))
        return result
    if name == "knowledge_search":
        def visible(source):
            return policy.source_visible(ctx.user, admin=ctx.admin, spreadsheet_id=source["fileId"],
                                         text=f"{source['title']} {source['domain']}")
        results = KnowledgeBaseStore(db_path).search(str(args.get("query") or ""), visible=visible)
        if not results:
            return {"results": [], "hint": "Bilgi tabanında eşleşen parça yok. Bilmiyorsan kimin bileceğini (kaynak "
                                            "sahibi ya da kişi defteri) söyle; tahmin etme."}
        return {"results": results}
    if name == "meeting_items":
        store = MeetingStore(db_path)
        status = args.get("status")
        items = store.overdue() if status == "gecikmiş" else store.items(status=status, limit=40)
        return {"items": items}
    if name == "report_subscription":
        email = (ctx.user or {}).get("email")
        if not email:
            return {"error": "Abonelik için kişi kaydınızda e-posta olmalı; admin sizi kişi kaydına ekleyebilir."}
        store = SubscriptionStore(db_path)
        action = args.get("action")
        if action == "list":
            return {"subscriptions": store.list(email)}
        if action == "unsubscribe":
            return {"stopped": store.unsubscribe(email, args.get("checkId") or None, args.get("project"))}
        check_id = str(args.get("checkId") or "").strip()
        from nora.modules.reports.report_checks import ReportCheckStore
        if not check_id or not ReportCheckStore(db_path, seed=False).get(check_id):
            return {"error": "Geçerli bir denetim kimliği gerekli (report_projects denetimleri listeler)."}
        project = str(args.get("project") or "").strip()
        if project:
            matched = ProjectSourceStore(db_path).match_project(project)
            if not matched:
                return {"error": f"Proje bulunamadı: {project}"}
            project = matched
            scopes = (ctx.user or {}).get("scopes") or []
            if scopes and not any(s.get("type") == "project" and s.get("value") == project for s in scopes):
                return {"error": "Bu proje yetki kapsamınızda değil; abonelik oluşturulmadı."}
        return {"subscribed": store.subscribe(email, check_id, project=project,
                                              cadence=args.get("cadence") or "daily")}
    if name == "action_link":
        catalog = CatalogStore(db_path)
        links = catalog.find_links(str(args.get("query") or ""))
        if not links:
            return {"error": "Bu iş için admin'in tanımladığı bir form/ekran bağlantısı yok."}
        try:
            return build_action_link(links[0], args.get("values") or {})
        except ValueError as error:
            return {"error": str(error), "link": {"title": links[0]["title"], "url": links[0]["url"]}}
    if name == "person_profile":
        return await _person_profile(args, ctx)
    if name == "admin_people_update":
        if not ctx.admin:
            return {"error": "Yalnızca admin kullanıcı ve yetki değiştirebilir."}
        people = PeopleStore(db_path)
        if args.get("undoBatchId"):
            return people.undo(str(args["undoBatchId"]).strip())
        try:
            return people.apply(list(args.get("changes") or []),
                                resolve_scope=make_scope_resolver(registry, ProjectSourceStore(db_path)))
        except ValueError as error:
            return {"applied": False, "error": str(error)}
    if name == "admin_org_fact":
        if not ctx.admin:
            return {"error": "Yalnızca admin kurum bilgisi kaydedebilir."}
        store = OrgFactStore(db_path)
        action = args.get("action")
        if action == "list":
            return {"facts": store.active()}
        if action == "retire":
            return {"retired": store.retire(int(args.get("factId") or 0))}
        try:
            return store.add(str(args.get("text") or ""), str(args.get("key") or ""))
        except ValueError as error:
            return {"saved": False, "error": str(error)}
    return {"error": "Unknown tool"}


async def _person_profile(args: dict, ctx: RootContext) -> dict:
    person = str(args.get("person") or "").strip()
    if not person:
        return {"error": "Kişi adı gerekli"}
    projects = ProjectSourceStore(ctx.db_path)
    project = projects.match_project(str(args.get("project") or "")) if args.get("project") else None
    source_id = projects.resolve(project, "puantaj") if project else (
        ctx.puantaj_source_id() if callable(ctx.puantaj_source_id) else None)
    if source_id and not policy.source_visible(ctx.user, admin=ctx.admin, spreadsheet_id=source_id,
                                               projects=_projects_of(ctx.db_path, source_id) | {project or ""},
                                               text="puantaj ik personel"):
        return {"error": "Bu personelin projesi yetki kapsamınızda değil."}
    result = {"person": person}
    try:
        from nora.modules.contacts.contact_store import get_contact_profile
        profile = get_contact_profile(person)
        if profile.get("status") == "resolved":
            contact = profile.get("contact") or profile
            result["contact"] = {k: contact.get(k) for k in ("displayName", "title", "department") if contact.get(k)}
    except Exception:
        pass
    if source_id:
        for measure in ("attendance_days", "overtime_hours"):
            try:
                data = await ctx.gas.call("sheet_attendance_person", {
                    "spreadsheetId": source_id, "person": person, "measure": measure, "period": "this_month"})
                result[measure] = {k: v for k, v in (data or {}).items()
                                   if not any(part in str(k).casefold() for part in PROFILE_SENSITIVE)}
            except Exception as error:
                result[measure] = {"error": str(error)[:160]}
    else:
        result["attendance"] = "Puantaj kaynağı bulunamadı."
    result["leave"] = ("İzin kaynağı Nora'yla paylaşılmadı (İzin Takip Merkez/Libya)."
                       if not projects.resolve(project or "", "izin") else "izin kaynağı kayıtlı; report_run_check "
                       "planned_leaves ile sorgulanabilir")
    result["note"] = "Maaş, T.C. ve iletişim bilgisi künyeye girmez."
    return result
