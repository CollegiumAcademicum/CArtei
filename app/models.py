from decimal import Decimal

from django.db import models
from django.urls import reverse
from django.utils.translation import gettext, gettext_lazy as _



class DeferBlobManager(models.Manager):
    """Default manager for mirrors with a file column: querysets skip the bytes,
    so lists of documents/proofs/damages don't pull every PDF or photo. Reading
    the attribute (only the download views do) fetches it in one extra query."""

    def __init__(self, blob_field):
        super().__init__()
        self.blob_field = blob_field

    def get_queryset(self):
        return super().get_queryset().defer(self.blob_field)

class AGStatus(models.TextChoices):
    ZU_AKTIV = "ZU_AKTIV", _("zu aktiv")
    AKTIV = "AKTIV", _("aktiv")
    NICHT_AUSREICHEND = "NICHT_AUSREICHEND", _("nicht ausreichend")
    IM_GESPRAECH = "IM_GESPRAECH", _("im Gespräch")
    INAKTIV = "INAKTIV", _("inaktiv")


class AGHealth(models.TextChoices):
    GESUND = "GESUND", _("gesund")
    KERNAUFGABEN = "KERNAUFGABEN", _("nur Kernaufgaben")
    KRITISCH = "KRITISCH", _("kritisch")
    TOT = "TOT", _("tot")


class NoteSourceGroup(models.TextChoices):
    MIETVERWALTUNG = "mietverwaltung", _("Mietverwaltung")
    CLUSTERSPRECHENDE = "clustersprechende", _("Clustersprechende")
    # Shared thread on room assignments — written by Mietverwaltung *and* Belegium.
    BELEGUNG = "belegung", _("Belegung")


class NoteSubjectType(models.TextChoices):
    TENANT = "tenant", _("Person")
    CLUSTER = "cluster", _("Cluster")
    WG = "wg", _("WG")
    ROOM_ASSIGNMENT = "room_assignment", _("Zimmerbelegung")


LOCALE_CHOICES = [("de", "Deutsch"), ("en", "English")]


class Tenant(models.Model):
    first_name = models.CharField(max_length=255)
    last_name = models.CharField(max_length=255)
    # Cache of FreeIPA `mail` for linked tenants (send via emails.current_email);
    # the only copy for unlinked ones. See cartei_db Tenant.email.
    email = models.CharField(max_length=255, default="")
    email_refreshed_at = models.DateTimeField(null=True, blank=True)
    # NULL for tenants added manually by Mietverwaltung (no LDAP account yet).
    intranet_username = models.CharField(max_length=255, unique=True, null=True, blank=True)
    intranet_uuid = models.UUIDField(unique=True, null=True, blank=True)
    preferred_name = models.CharField(max_length=255, null=True, blank=True)
    pronouns = models.CharField(max_length=255, null=True, blank=True)
    # Cache of the Keycloak `locale` claim, refreshed at login (app/auth). Unknown
    # codes from Keycloak are kept as-is, so no model-level choices (they would
    # fail validation); the form offers LOCALE_CHOICES. See cartei_db Tenant.locale.
    locale = models.CharField(
        max_length=35, null=True, blank=True,
        help_text=_("Wird bei der nächsten Anmeldung mit der Sprache aus Keycloak überschrieben."),
    )
    date_of_birth = models.DateField(null=True, blank=True)
    phone = models.CharField(max_length=50, null=True, blank=True)
    is_flinta = models.BooleanField(default=False)
    barrier_free_needed = models.BooleanField(default=False)
    mailbox_list_opt_in = models.BooleanField(default=False)
    profile_setup_completed_at = models.DateTimeField(null=True, blank=True)
    soli_miete_wunsch = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0"))
    comments = models.TextField(null=True, blank=True)

    class Meta:
        managed = False
        db_table = "tenant"

    def __str__(self) -> str:
        return f"{self.first_name} {self.last_name} ({self.intranet_username or 'kein Account'})"

    def get_locale_display(self) -> str | None:
        return dict(LOCALE_CHOICES).get(self.locale, self.locale)

    def get_absolute_url(self) -> str:
        return reverse("tenant_detail", args=[self.pk])


class AGAbfrage(models.Model):
    date = models.DateField()
    label = models.CharField(max_length=255, null=True, blank=True)
    ends_at = models.DateField()
    grace_ends_at = models.DateField()

    class Meta:
        managed = False
        db_table = "ag_abfrage"
        ordering = ["-date"]

    def __str__(self) -> str:
        return self.label or gettext("Abfrage %(date)s") % {"date": self.ends_at}

    @property
    def state(self) -> str:
        from datetime import date
        today = date.today()
        if today <= self.ends_at:
            return "open"
        if today <= self.grace_ends_at:
            return "grace"
        return "closed"

    @property
    def user_state(self) -> str:
        return "open" if self.state in ("open", "grace") else "closed"

    STATE_LABELS = {"open": _("offen"), "grace": _("Nachfrist"), "closed": _("geschlossen")}

    @property
    def state_label(self) -> str:
        return self.STATE_LABELS[self.state]

    @property
    def user_state_label(self) -> str:
        return self.STATE_LABELS[self.user_state]

    def can_ag_edit(self) -> bool:
        return self.state in ("open", "grace")


class AGAbfrageResult(models.Model):
    abfrage = models.ForeignKey(AGAbfrage, on_delete=models.DO_NOTHING, db_constraint=False)
    ag_name = models.CharField(max_length=255)
    tenant = models.ForeignKey(Tenant, on_delete=models.DO_NOTHING, db_constraint=False)
    status = models.CharField(max_length=50, choices=AGStatus.choices)
    note = models.TextField(null=True, blank=True)

    class Meta:
        managed = False
        db_table = "ag_abfrage_result"


class AGAbfrageHealth(models.Model):
    abfrage = models.ForeignKey(AGAbfrage, on_delete=models.DO_NOTHING, db_constraint=False)
    ag_name = models.CharField(max_length=255)
    health = models.CharField(max_length=50, choices=AGHealth.choices)
    note = models.TextField(null=True, blank=True)

    class Meta:
        managed = False
        db_table = "ag_abfrage_health"


class InternalNote(models.Model):
    body = models.TextField()
    source_group = models.CharField(max_length=50, choices=NoteSourceGroup.choices)
    subject_type = models.CharField(max_length=50, choices=NoteSubjectType.choices)
    subject_id = models.IntegerField()
    created_at = models.DateTimeField()
    created_by = models.ForeignKey(
        Tenant, on_delete=models.DO_NOTHING, db_constraint=False, related_name="+"
    )
    deleted_at = models.DateTimeField(null=True, blank=True)
    deleted_by = models.ForeignKey(
        Tenant, on_delete=models.DO_NOTHING, db_constraint=False,
        null=True, blank=True, related_name="+"
    )

    class Meta:
        managed = False
        db_table = "internal_note"


class Building(models.Model):
    name = models.CharField(max_length=255, unique=True)
    street = models.CharField(max_length=255)
    postal_code = models.CharField(max_length=5)
    city = models.CharField(max_length=255)

    class Meta:
        managed = False
        db_table = "building"

    def __str__(self) -> str:
        return self.name


class WG(models.Model):
    building = models.ForeignKey(Building, on_delete=models.DO_NOTHING, db_constraint=False)
    name = models.CharField(max_length=255)
    cluster = models.CharField(max_length=3, null=True, blank=True)

    class Meta:
        managed = False
        db_table = "wg"

    def __str__(self) -> str:
        return self.name


class Room(models.Model):
    wg = models.ForeignKey(WG, on_delete=models.DO_NOTHING, db_constraint=False)
    name = models.CharField(max_length=255)
    size_sqm = models.DecimalField(max_digits=8, decimal_places=2)
    has_mattress = models.BooleanField(default=False)
    has_bed = models.BooleanField(default=False)
    has_table = models.BooleanField(default=False)
    has_closet = models.BooleanField(default=False)
    freifinanziert = models.BooleanField(default=False)

    class Meta:
        managed = False
        db_table = "room"

    def __str__(self) -> str:
        return self.name


class TenantRoomAssignment(models.Model):
    tenant = models.ForeignKey(Tenant, on_delete=models.DO_NOTHING, db_constraint=False)
    room = models.ForeignKey(Room, on_delete=models.DO_NOTHING, db_constraint=False)
    moved_in = models.DateField()
    moved_out = models.DateField(null=True, blank=True)
    mailbox_key_received = models.DateField(null=True, blank=True)
    mailbox_key_returned = models.DateField(null=True, blank=True)
    is_sublet = models.BooleanField(default=False)
    sublet_of_tenant = models.ForeignKey(
        Tenant, null=True, blank=True, on_delete=models.DO_NOTHING,
        db_constraint=False, related_name="+",
    )
    key_received = models.DateField(null=True, blank=True)
    key_returned = models.DateField(null=True, blank=True)
    deposit_iban = models.CharField(max_length=255, null=True, blank=True)
    deposit_amount = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)

    class Meta:
        managed = False
        db_table = "tenant_room_assignment"


class EnrollmentType(models.TextChoices):
    STUDY = "STUDY", _("Studium")
    APPRENTICESHIP = "APPRENTICESHIP", _("Ausbildung")
    SCHUELER = "SCHUELER", _("Schülerin")
    FSJ = "FSJ", _("Freiwilliges Soziales Jahr")


class EnrollmentProof(models.Model):
    tenant = models.ForeignKey(Tenant, on_delete=models.DO_NOTHING, db_constraint=False, related_name="enrollment_proofs")
    enrollment_type = models.CharField(max_length=50, choices=EnrollmentType.choices)
    field_of_study = models.CharField(max_length=255, null=True, blank=True)
    educational_institution = models.CharField(max_length=255, null=True, blank=True)
    file_name = models.CharField(max_length=255)
    file_data = models.BinaryField()
    uploaded_at = models.DateTimeField()
    uploaded_by = models.ForeignKey(Tenant, on_delete=models.DO_NOTHING, db_constraint=False, null=True, blank=True, related_name="uploaded_proofs", db_column="uploaded_by_id")
    last_edited_at = models.DateTimeField(null=True, blank=True)
    last_edited_by = models.ForeignKey(Tenant, on_delete=models.DO_NOTHING, db_constraint=False, null=True, blank=True, related_name="edited_proofs", db_column="last_edited_by_id")
    valid_until = models.DateField()
    verified_by = models.ForeignKey(Tenant, on_delete=models.DO_NOTHING, db_constraint=False, null=True, blank=True, related_name="verified_proofs", db_column="verified_by_id")
    verified_at = models.DateTimeField(null=True, blank=True)
    needs_human_review = models.BooleanField(default=False)
    review_reason = models.CharField(max_length=255, null=True, blank=True)

    objects = DeferBlobManager("file_data")

    class Meta:
        managed = False
        db_table = "enrollment_proof"


class DocumentType(models.TextChoices):
    DATENSCHUTZ = "datenschutz", _("Datenschutz")
    PHOTOERLAUBNIS = "photoerlaubnis", _("Fotoerlaubnis")
    VERTRAULICHKEITSERKLAERUNG = "vertraulichkeitserklaerung", _("Vertraulichkeitserklärung")
    MIETVERTRAG = "mietvertrag", _("Mietvertrag")
    MIETBEDINGUNGEN = "mietbedingungen", _("Allgemeine Mietbedingungen")
    SEPA_LASTSCHRIFTMANDAT = "sepa_lastschriftmandat", _("SEPA-Lastschriftmandat")
    BESCHEID_AUSBILDUNGSSTELLE = "bescheid_ausbildungsstelle", _("Bescheid für Ausbildungsstellen")
    SELBSTVERPFLICHTUNG_ENGAGEMENT = "selbstverpflichtung_engagement", _("Selbstverpflichtung Engagement")


class TenantDocumentBase(models.Model):
    """Shared columns for every per-type per-tenant document mirror, keyed on the
    person. Abstract, no signed_at — DocumentBase adds the common single signed_at;
    Mietvertrag carries its own two-party signing dates instead."""
    tenant = models.ForeignKey(Tenant, on_delete=models.DO_NOTHING, db_constraint=False, related_name="%(class)ss")
    file_name = models.CharField(max_length=255)
    file_data = models.BinaryField()
    uploaded_at = models.DateTimeField()
    uploaded_by = models.ForeignKey(Tenant, on_delete=models.DO_NOTHING, db_constraint=False, related_name="%(class)s_uploaded", db_column="uploaded_by_id")
    revoked_at = models.DateTimeField(null=True, blank=True)
    revoked_by = models.ForeignKey(Tenant, on_delete=models.DO_NOTHING, db_constraint=False, null=True, blank=True, related_name="%(class)s_revoked", db_column="revoked_by_id")
    revoked_note = models.TextField(null=True, blank=True)

    objects = DeferBlobManager("file_data")

    class Meta:
        abstract = True


class DocumentBase(TenantDocumentBase):
    """TenantDocumentBase plus the common single signed_at date."""
    signed_at = models.DateField()

    class Meta:
        abstract = True


class DatenschutzDocument(DocumentBase):
    class Meta:
        managed = False
        db_table = "datenschutz_document"


class PhotoerlaubnisDocument(DocumentBase):
    class Meta:
        managed = False
        db_table = "photoerlaubnis_document"


class VertraulichkeitserklaerungDocument(DocumentBase):
    class Meta:
        managed = False
        db_table = "vertraulichkeitserklaerung_document"


class ClearanceAction(models.TextChoices):
    GRANT = "GRANT", "Gewährt"
    REGRANT = "REGRANT", "Erneut gewährt"
    REVOKE = "REVOKE", "Entzogen"


class ConfidentialityClearanceEvent(models.Model):
    """Append-only log of confidentiality_clearance grants/revocations (#65)."""
    tenant = models.ForeignKey(Tenant, on_delete=models.DO_NOTHING, db_constraint=False, related_name="clearance_events")
    document = models.ForeignKey(VertraulichkeitserklaerungDocument, on_delete=models.DO_NOTHING, db_constraint=False, db_column="document_id", related_name="clearance_events")
    action = models.CharField(max_length=20, choices=ClearanceAction.choices)
    actor = models.ForeignKey(Tenant, on_delete=models.DO_NOTHING, db_constraint=False, null=True, blank=True, db_column="actor_id", related_name="+")
    created_at = models.DateTimeField()

    class Meta:
        managed = False
        db_table = "confidentiality_clearance_event"


class AGMembershipAction(models.TextChoices):
    JOIN = "JOIN", "Beigetreten"
    LEAVE = "LEAVE", "Verlassen"


class AGMembershipEvent(models.Model):
    """Append-only log of AG/INI joins/leaves in FreeIPA (dashboard or engagement
    check). tenant NULL = LDAP member without a tenant row; actor_username = who
    acted (the real person when impersonating)."""
    tenant = models.ForeignKey(Tenant, on_delete=models.DO_NOTHING, db_constraint=False, null=True, blank=True, related_name="ag_membership_events")
    uid = models.TextField()
    group_cn = models.TextField()
    action = models.CharField(max_length=10, choices=AGMembershipAction.choices)
    actor_username = models.TextField()
    created_at = models.DateTimeField()

    class Meta:
        managed = False
        db_table = "ag_membership_event"


class AssignmentDocumentType(models.TextChoices):
    WOHNUNGSGEBERBESCHEINIGUNG = "wohnungsgeberbescheinigung", _("Wohnungsgeberbescheinigung")


class RoomAssignmentDocumentBase(models.Model):
    """Shared columns for every per-type room-assignment document mirror.
    Abstract — each concrete subclass maps its own managed=False table."""
    assignment = models.ForeignKey(
        TenantRoomAssignment, on_delete=models.DO_NOTHING, db_constraint=False,
        related_name="%(class)ss", db_column="tenant_room_assignment_id",
    )
    file_name = models.CharField(max_length=255)
    file_data = models.BinaryField()
    uploaded_at = models.DateTimeField()
    uploaded_by = models.ForeignKey(
        Tenant, on_delete=models.DO_NOTHING, db_constraint=False,
        related_name="%(class)s_uploaded", db_column="uploaded_by_id",
    )
    revoked_at = models.DateTimeField(null=True, blank=True)
    revoked_by = models.ForeignKey(
        Tenant, on_delete=models.DO_NOTHING, db_constraint=False, null=True, blank=True,
        related_name="%(class)s_revoked", db_column="revoked_by_id",
    )
    revoked_note = models.TextField(null=True, blank=True)

    objects = DeferBlobManager("file_data")

    class Meta:
        abstract = True


class MietvertragDocument(TenantDocumentBase):
    renter_signed_at = models.DateField()
    company_signed_at = models.DateField()
    company_signed_by = models.ForeignKey(
        Tenant, on_delete=models.DO_NOTHING, db_constraint=False,
        related_name="+", db_column="company_signed_by_id",
    )

    class Meta:
        managed = False
        db_table = "mietvertrag_document"


class MietbedingungenDocument(DocumentBase):
    class Meta:
        managed = False
        db_table = "mietbedingungen_document"


class SepaLastschriftmandatDocument(DocumentBase):
    """SEPA-Lastschriftmandat: signed mandate plus its structured fields."""
    mandatsreferenz = models.CharField(max_length=255)
    kontoinhaber = models.CharField(max_length=255)
    bank_name = models.CharField(max_length=255)
    iban = models.CharField(max_length=34)
    bic = models.CharField(max_length=11)

    class Meta:
        managed = False
        db_table = "sepa_lastschriftmandat_document"


class BescheidAusbildungsstelleDocument(DocumentBase):
    """signed_at plus the CA-side signer (who signed the Bescheid)."""
    signed_by = models.ForeignKey(
        Tenant, on_delete=models.DO_NOTHING, db_constraint=False,
        related_name="+", db_column="signed_by_id",
    )

    class Meta:
        managed = False
        db_table = "bescheid_ausbildungsstelle_document"


class SelbstverpflichtungEngagementDocument(DocumentBase):
    class Meta:
        managed = False
        db_table = "selbstverpflichtung_engagement_document"


class WohnungsgeberbescheinigungDocument(RoomAssignmentDocumentBase):
    signed_at = models.DateField()
    company_signed_by = models.ForeignKey(
        Tenant, on_delete=models.DO_NOTHING, db_constraint=False,
        related_name="+", db_column="company_signed_by_id",
    )

    class Meta:
        managed = False
        db_table = "wohnungsgeberbescheinigung_document"


# document_type value -> mirror model. Single source for views/templates.
# Mietvertrag/Mietbedingungen are per-tenant documents; Mietvertrag carries its
# own two-party signing fields (renter_signed_at / company_signed_at).
DOCUMENT_MODELS = {
    DocumentType.DATENSCHUTZ.value: DatenschutzDocument,
    DocumentType.PHOTOERLAUBNIS.value: PhotoerlaubnisDocument,
    DocumentType.VERTRAULICHKEITSERKLAERUNG.value: VertraulichkeitserklaerungDocument,
    DocumentType.MIETVERTRAG.value: MietvertragDocument,
    DocumentType.MIETBEDINGUNGEN.value: MietbedingungenDocument,
    DocumentType.SEPA_LASTSCHRIFTMANDAT.value: SepaLastschriftmandatDocument,
    DocumentType.BESCHEID_AUSBILDUNGSSTELLE.value: BescheidAusbildungsstelleDocument,
    DocumentType.SELBSTVERPFLICHTUNG_ENGAGEMENT.value: SelbstverpflichtungEngagementDocument,
}

# Who may *read* a document type. Write (upload/revoke) is always Mietverwaltung
# /admin. Default readers are owner/MV/admin; a few types widen to one more role
# that sees that type and nothing else (SEPA: Finanzierung, VE: granter,
# Photoerlaubnis: Öffentlichkeit).
DEFAULT_DOCUMENT_READERS = frozenset({"owner", "mietverwaltung", "admin"})
DOCUMENT_READERS = {
    DocumentType.SEPA_LASTSCHRIFTMANDAT.value:
        frozenset({"owner", "mietverwaltung", "admin", "finanzierung"}),
    # Granters check the VE before granting confidentiality_clearance (#65).
    DocumentType.VERTRAULICHKEITSERKLAERUNG.value:
        frozenset({"owner", "mietverwaltung", "admin", "granter"}),
    # AG Öffentlichkeit checks Photoerlaubnis status and PDF before publishing photos.
    DocumentType.PHOTOERLAUBNIS.value:
        frozenset({"owner", "mietverwaltung", "admin", "oeffentlichkeit"}),
}


def document_readers(document_type: str) -> frozenset:
    return DOCUMENT_READERS.get(document_type, DEFAULT_DOCUMENT_READERS)


ASSIGNMENT_DOCUMENT_MODELS = {
    AssignmentDocumentType.WOHNUNGSGEBERBESCHEINIGUNG.value: WohnungsgeberbescheinigungDocument,
}


class DamageSize(models.TextChoices):
    LT1 = "LT1", "< 1 cm"
    MID = "MID", "1–5 cm"
    GT = "GT", "> 5 cm"


class RoomDamageLine(models.TextChoices):
    BODEN_FLECKEN = "BODEN_FLECKEN", _("Boden – Flecken")
    BODEN_LOECHER = "BODEN_LOECHER", _("Boden – Löcher")
    FUSSLEISTE_FLECKEN = "FUSSLEISTE_FLECKEN", _("Fußleiste – Flecken")
    WAND_FLECKEN = "WAND_FLECKEN", _("Wände – Flecken")
    WAND_LOECHER = "WAND_LOECHER", _("Wände – Löcher")
    WAND_KLEBER = "WAND_KLEBER", _("Wände – Kleberückstände")
    TUER_FLECKEN = "TUER_FLECKEN", _("Tür – Flecken")
    TUER_LOECHER = "TUER_LOECHER", _("Tür – Löcher")
    FENSTER_RAHMEN_FLECKEN = "FENSTER_RAHMEN_FLECKEN", _("Fenster – Flecken Rahmen")
    FENSTER_BANK_FLECKEN = "FENSTER_BANK_FLECKEN", _("Fenster – Flecken Fensterbank")
    FENSTER_KLEBER = "FENSTER_KLEBER", _("Fenster – Kleberückstände")
    BETT_FLECKEN = "BETT_FLECKEN", _("Bett – Flecken")
    BETT_LOECHER = "BETT_LOECHER", _("Bett – Löcher")
    MATRATZE_FLECKEN = "MATRATZE_FLECKEN", _("Matratze – Flecken")
    SCHREIBTISCH_FLECKEN = "SCHREIBTISCH_FLECKEN", _("Schreibtisch – Flecken")
    SCHREIBTISCH_LOECHER = "SCHREIBTISCH_LOECHER", _("Schreibtisch – Löcher")
    SCHRANK_FLECKEN = "SCHRANK_FLECKEN", _("Schrank – Flecken")
    SCHRANK_LOECHER = "SCHRANK_LOECHER", _("Schrank – Löcher")
    SONSTIGES = "SONSTIGES", _("Sonstiges")


class WGDamageLine(models.TextChoices):
    BAD_FLECK = "BAD_FLECK", _("Bad – Fleck")
    BAD_LOCH = "BAD_LOCH", _("Bad – Loch")
    BAD_KLEBER = "BAD_KLEBER", _("Bad – Kleberückstände")
    BAD_SONSTIGES = "BAD_SONSTIGES", _("Bad – Sonstiges")
    KUECHE_FLECK = "KUECHE_FLECK", _("Küche – Fleck")
    KUECHE_LOCH = "KUECHE_LOCH", _("Küche – Loch")
    KUECHE_KLEBER = "KUECHE_KLEBER", _("Küche – Kleberückstände")
    KUECHE_SONSTIGES = "KUECHE_SONSTIGES", _("Küche – Sonstiges")
    GEMEINSCHAFT_FLECK = "GEMEINSCHAFT_FLECK", _("Gemeinschaftsfläche – Fleck")
    GEMEINSCHAFT_LOCH = "GEMEINSCHAFT_LOCH", _("Gemeinschaftsfläche – Loch")
    GEMEINSCHAFT_KLEBER = "GEMEINSCHAFT_KLEBER", _("Gemeinschaftsfläche – Kleberückstände")
    GEMEINSCHAFT_SONSTIGES = "GEMEINSCHAFT_SONSTIGES", _("Gemeinschaftsfläche – Sonstiges")


class DamageBase(models.Model):
    size = models.CharField(max_length=8, choices=DamageSize.choices, null=True, blank=True)
    note = models.TextField(null=True, blank=True)
    created_at = models.DateTimeField()
    created_by = models.ForeignKey(
        Tenant, on_delete=models.DO_NOTHING, db_constraint=False,
        related_name="+", db_column="created_by_id",
    )
    fixed_at = models.DateTimeField(null=True, blank=True)
    fixed_by = models.ForeignKey(
        Tenant, on_delete=models.DO_NOTHING, db_constraint=False, null=True, blank=True,
        related_name="+", db_column="fixed_by_id",
    )
    photo_name = models.TextField(null=True, blank=True)
    photo_data = models.BinaryField(null=True, blank=True)

    objects = DeferBlobManager("photo_data")

    class Meta:
        abstract = True
        managed = False

    @property
    def is_open(self):
        return self.fixed_at is None

    @property
    def has_photo(self):
        return bool(self.photo_name)


class RoomDamage(DamageBase):
    room = models.ForeignKey(
        Room, on_delete=models.DO_NOTHING, db_constraint=False,
        related_name="damages", db_column="room_id",
    )
    line = models.CharField(max_length=32, choices=RoomDamageLine.choices)

    class Meta:
        managed = False
        db_table = "room_damage"


class WGDamage(DamageBase):
    wg = models.ForeignKey(
        WG, on_delete=models.DO_NOTHING, db_constraint=False,
        related_name="damages", db_column="wg_id",
    )
    line = models.CharField(max_length=32, choices=WGDamageLine.choices)

    class Meta:
        managed = False
        db_table = "wg_damage"


class Uebergabe(models.Model):
    """Mirror of cartei_db.uebergabe — one room handover. Thin anchor; damages
    recorded during it are plain RoomDamage/WGDamage rows."""
    room = models.ForeignKey(Room, on_delete=models.DO_NOTHING, db_constraint=False)
    outgoing_assignment = models.ForeignKey(
        TenantRoomAssignment, on_delete=models.DO_NOTHING, db_constraint=False,
        null=True, blank=True, db_column="outgoing_assignment_id", related_name="+",
    )
    incoming_assignment = models.ForeignKey(
        TenantRoomAssignment, on_delete=models.DO_NOTHING, db_constraint=False,
        null=True, blank=True, db_column="incoming_assignment_id", related_name="+",
    )
    conducted_by = models.ForeignKey(
        Tenant, on_delete=models.DO_NOTHING, db_constraint=False,
        related_name="+", db_column="conducted_by_id",
    )
    conducted_at = models.DateTimeField()
    completed_at = models.DateTimeField(null=True, blank=True)
    note = models.TextField(null=True, blank=True)

    class Meta:
        managed = False
        db_table = "uebergabe"


class SessionEndReason(models.TextChoices):
    LOGOUT = "LOGOUT", "Abgemeldet"
    REVOKED = "REVOKED", "Beendet (Admin)"
    EXPIRED = "EXPIRED", "Abgelaufen"


class UserSession(models.Model):
    """Mirror of cartei_db.user_session — login-time metadata for a Django web
    session. Identity is the LDAP/intranet username, matching Tenant.intranet_username."""
    session_key = models.CharField(max_length=40, unique=True)
    username = models.CharField(max_length=150)
    ip_address = models.CharField(max_length=45, null=True, blank=True)
    user_agent = models.TextField(null=True, blank=True)
    created_at = models.DateTimeField()
    # Set when the session ends; the row then stays as login history for
    # SESSION_HISTORY_DAYS (purge_sessions), CArtei#45.
    ended_at = models.DateTimeField(null=True, blank=True)
    end_reason = models.CharField(max_length=10, choices=SessionEndReason.choices, null=True, blank=True)

    class Meta:
        managed = False
        db_table = "user_session"


class ImpersonationEvent(models.Model):
    """Mirror of cartei_db.impersonation_event — append-only audit log of
    superuser impersonation (one row per start and per stop). Identity is the
    LDAP/intranet username. The table is immutable at the DB level; this app
    only ever inserts."""

    class Action(models.TextChoices):
        START = "START", "Start"
        STOP = "STOP", "Stop"

    impersonator_username = models.CharField(max_length=150)
    target_username = models.CharField(max_length=150)
    action = models.CharField(max_length=5, choices=Action.choices)
    created_at = models.DateTimeField()

    class Meta:
        managed = False
        db_table = "impersonation_event"


class GmbhGeschaeftsfuehrungMember(models.Model):
    """Mirror of cartei_db.gmbh_geschaeftsfuehrung_member — a tenant on the GmbH
    Geschäftsführung for a term; their first + last name is printed at the bottom
    of official documents, and they may sign for the GmbH in that term
    (app/signatories.py). ends_on NULL = still in office."""
    tenant = models.ForeignKey(
        Tenant, on_delete=models.DO_NOTHING, db_constraint=False, related_name="+",
    )
    starts_on = models.DateField()
    ends_on = models.DateField(null=True, blank=True)

    class Meta:
        managed = False
        db_table = "gmbh_geschaeftsfuehrung_member"


class GmbhZeichnungsberechtigung(models.Model):
    """Mirror of cartei_db.gmbh_zeichnungsberechtigung — a tenant allowed to sign
    on behalf of the GmbH for a term without being on the Geschäftsführung."""
    tenant = models.ForeignKey(
        Tenant, on_delete=models.DO_NOTHING, db_constraint=False, related_name="+",
    )
    starts_on = models.DateField()
    ends_on = models.DateField(null=True, blank=True)

    class Meta:
        managed = False
        db_table = "gmbh_zeichnungsberechtigung"


class EntityHistory(models.Model):
    """Mirror of cartei_db.entity_history — written only by the audit_history()
    trigger. Each row is the row's state *before* an UPDATE/DELETE (excluded
    columns stripped); the state after is the next snapshot or the live row."""

    entity_type = models.CharField(max_length=255)
    entity_id = models.IntegerField()
    snapshot = models.JSONField()
    changed_at = models.DateTimeField()
    changed_by = models.CharField(max_length=255)
    change_source = models.CharField(max_length=255)

    class Meta:
        managed = False
        db_table = "entity_history"


class DamageCost(models.Model):
    """Mirror of cartei_db.damage_cost — configurable base deduction cost per
    damage line + size (and key replacement fees). `size` is NULL for sizeless items."""

    line = models.TextField()
    size = models.TextField(null=True, blank=True)
    base_cost = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0.00"))

    class Meta:
        managed = False
        db_table = "damage_cost"
        unique_together = (("line", "size"),)


class DepositSettlement(models.Model):
    """Mirror of cartei_db.deposit_settlement — Kautionsabrechnung per assignment.

    `deposit_amount`, `calculated_deduction`, and `settled_items` are NULL
    while open/draft and populated as a frozen snapshot when settled.
    """

    assignment = models.OneToOneField(
        TenantRoomAssignment, on_delete=models.DO_NOTHING, db_constraint=False,
        related_name="deposit_settlement", db_column="assignment_id",
    )
    override_deduction = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    item_overrides = models.JSONField(default=dict)
    note = models.TextField(null=True, blank=True)
    settled_at = models.DateTimeField(null=True, blank=True)
    settled_by = models.ForeignKey(
        Tenant, null=True, blank=True, on_delete=models.DO_NOTHING,
        db_constraint=False, related_name="+", db_column="settled_by_id",
    )
    deposit_amount = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    calculated_deduction = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    settled_items = models.JSONField(null=True, blank=True)

    class Meta:
        managed = False
        db_table = "deposit_settlement"
