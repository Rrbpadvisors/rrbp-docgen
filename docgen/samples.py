"""First-run seed: letterheads, starter templates, a demo client, and a raw sample
document for trying out Template Studio. Starter templates are flagged for review
so a partner checks the wording before they are used for a real client."""
from __future__ import annotations

from pathlib import Path

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Pt, Inches

from . import layout, paths, templater

FONT = "Cambria"


def _doc():
    d = Document()
    st = d.styles["Normal"]
    st.font.name = FONT
    st.font.size = Pt(11)
    st.paragraph_format.space_after = Pt(6)
    st.paragraph_format.line_spacing = 1.15
    for s in d.sections:
        s.page_width, s.page_height = Inches(8.27), Inches(11.69)
        s.left_margin = s.right_margin = Inches(1)
    return d


def build(blocks, out: Path) -> Path:
    """blocks: list of (kind, text). kinds: title, center, bold, p, just, right, gap, table:<spec>."""
    d = _doc()
    for kind, text in blocks:
        if kind == "gap":
            d.add_paragraph()
            continue
        if kind == "attendance":
            _attendance(d)
            continue
        p = d.add_paragraph()
        r = p.add_run(text)
        if kind == "title":
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            r.bold = True
            r.font.size = Pt(12)
        elif kind == "center":
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        elif kind == "bold":
            r.bold = True
        elif kind == "just":
            p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        elif kind == "right":
            p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        elif kind == "u":
            r.bold = True
            r.underline = True
    d.save(str(out))
    return out


def _attendance(d):
    t = d.add_table(rows=4, cols=5)
    t.style = "Table Grid"
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    heads = ["Sr. No.", "Name of Director", "DIN", "Designation", "Signature"]
    for i, h in enumerate(heads):
        c = t.rows[0].cells[i]
        c.text = ""
        c.paragraphs[0].add_run(h).bold = True
    t.rows[1].cells[0].text = "{%tr for d in directors %}"
    vals = ["{{ loop.index }}", "{{ d.name }}", "{{ d.din }}", "{{ d.designation }}", ""]
    for i, v in enumerate(vals):
        t.rows[2].cells[i].text = v
    t.rows[3].cells[0].text = "{%tr endfor %}"


SIGN_COMPANY = [
    ("gap", ""),
    ("bold", "For {{ entity.name }}"),
    ("gap", ""), ("gap", ""),
    ("p", "{{ signatory.name }}"),
    ("p", "{{ signatory.designation }}"),
    ("p", "{%if signatory.din %}DIN: {{ signatory.din }}{%endif%}"),
    ("p", "Place: {{ doc.place }}"),
    ("p", "Date: {{ doc.date | long_date }}"),
]

CTC_HEAD = ("title", "CERTIFIED TRUE COPY OF THE RESOLUTION PASSED BY THE BOARD OF DIRECTORS OF "
            "{{ entity.name | upper }} AT ITS {{ meeting.number | upper }} MEETING HELD ON "
            "{{ meeting.date | long_date | upper }} AT {{ meeting.time | upper }} AT {{ meeting.venue | upper }}")

CTC_FOOT = [
    ("gap", ""),
    ("bold", "CERTIFIED TRUE COPY"),
    ("bold", "For {{ entity.name }}"),
    ("gap", ""), ("gap", ""),
    ("p", "{{ signatory.name }}"),
    ("p", "{{ signatory.designation }}"),
    ("p", "{%if signatory.din %}DIN: {{ signatory.din }}{%endif%}"),
    ("p", "Address: {{ signatory.address }}"),
    ("p", "Place: {{ doc.place }}    Date: {{ doc.date | long_date }}"),
]

STARTERS = [
    dict(title="Notice of Board Meeting", category="Board Meetings", doc_type="Notice",
         tags="notice board meeting 173", law_ref="Companies Act 2013 s.173(3); SS-1",
         applies_to="All companies",
         blocks=[
             ("right", "Date: {{ doc.date | long_date }}"),
             ("p", "To,"),
             ("p", "All the Directors of {{ entity.name }}"),
             ("gap", ""),
             ("u", "Sub: Notice of the {{ meeting.number }} Meeting of the Board of Directors"),
             ("p", "Dear Sir/Madam,"),
             ("just", "Notice is hereby given that the {{ meeting.number }} Meeting of the Board of Directors of "
                      "{{ entity.name }} (“the Company”) will be held on {{ meeting.date | weekday }}, "
                      "{{ meeting.date | long_date }} at {{ meeting.time }} at {{ meeting.venue }}"
                      "{%if meeting.mode %} ({{ meeting.mode }}){%endif%} to transact the business set out in "
                      "the agenda enclosed herewith."),
             ("just", "Directors who wish to participate through video conferencing or other audio-visual means "
                      "are requested to inform the Company in advance so that the necessary arrangements can "
                      "be made."),
             ("p", "Kindly make it convenient to attend the meeting."),
             *SIGN_COMPANY,
             ("p", "Encl.: Agenda and notes to agenda"),
             ("gap", ""),
             ("bold", "Copy to:"),
             ("p", "{%p for d in directors %}"),
             ("p", "{{ loop.index }}. {{ d.name | title_case }} (DIN: {{ d.din }}) – {{ d.designation }}"),
             ("p", "{%p endfor %}"),
         ]),
    dict(title="Agenda for Board Meeting", category="Board Meetings", doc_type="Agenda",
         tags="agenda board meeting", law_ref="SS-1", applies_to="All companies",
         blocks=[
             ("title", "{{ entity.name | upper }}"),
             ("center", "{%if entity.cin %}CIN: {{ entity.cin }}{%endif%}"),
             ("title", "AGENDA FOR THE {{ meeting.number | upper }} MEETING OF THE BOARD OF DIRECTORS"),
             ("center", "Day & Date: {{ meeting.date | weekday }}, {{ meeting.date | long_date }}   |   "
                        "Time: {{ meeting.time }}"),
             ("center", "Venue: {{ meeting.venue }}"),
             ("gap", ""),
             ("p", "1. To elect the Chairperson of the meeting, if required."),
             ("p", "2. To grant leave of absence, if any."),
             ("p", "3. To confirm the minutes of the previous meeting of the Board."),
             ("p", "4. To note the disclosures of interest received from Directors under Section 184(1) "
                   "(Form MBP-1) and declarations under Section 164(2) (Form DIR-8)."),
             ("p", "5. {{ custom.agenda_item_5 }}"),
             ("p", "6. {{ custom.agenda_item_6 }}"),
             ("p", "7. Any other business with the permission of the Chairperson."),
             *SIGN_COMPANY,
         ]),
    dict(title="Attendance Sheet - Board Meeting", category="Board Meetings", doc_type="Other",
         tags="attendance register board", law_ref="SS-1", applies_to="All companies",
         blocks=[
             ("title", "{{ entity.name | upper }}"),
             ("title", "ATTENDANCE SHEET – {{ meeting.number | upper }} MEETING OF THE BOARD OF DIRECTORS"),
             ("center", "held on {{ meeting.date | long_date }} at {{ meeting.time }} at {{ meeting.venue }}"),
             ("gap", ""),
             ("attendance", ""),
             ("gap", ""),
             ("p", "In attendance: {{ custom.in_attendance }}"),
         ]),
    dict(title="CTC - Opening of Bank Account", category="Board Meetings", doc_type="Resolution",
         tags="bank account opening resolution ctc 179", law_ref="Companies Act 2013 s.179",
         applies_to="All companies",
         blocks=[
             CTC_HEAD, ("gap", ""),
             ("just", "“RESOLVED THAT a current account be opened in the name of the Company with "
                      "{{ custom.bank_name }}, {{ custom.bank_branch }} Branch (“the Bank”) and that the "
                      "Bank be and is hereby authorised to honour cheques, bills of exchange, promissory notes and "
                      "other instruments, and to act on any instructions given on behalf of the Company, when "
                      "signed or given by {{ custom.operating_instructions }}."),
             ("just", "RESOLVED FURTHER THAT {{ directors | join_and('name') }}, Directors of the Company, be and "
                      "are hereby severally authorised to sign and submit the account opening form, KYC documents "
                      "and such other documents as the Bank may require, and to do all such acts, deeds and "
                      "things as may be necessary to give effect to this resolution."),
             ("just", "RESOLVED FURTHER THAT a copy of this resolution certified to be true by any Director or the "
                      "Company Secretary of the Company be furnished to the Bank and to such other persons or "
                      "authorities as may be required.”"),
             *CTC_FOOT,
         ]),
    dict(title="Special Resolution - Borrowing Limits s.180(1)(c)", category="General Meetings",
         doc_type="Resolution", tags="borrowing 180 special resolution limit",
         law_ref="Companies Act 2013 s.180(1)(c)", applies_to="Public Limited",
         blocks=[
             ("title", "CERTIFIED TRUE COPY OF THE SPECIAL RESOLUTION PASSED BY THE MEMBERS OF "
                       "{{ entity.name | upper }} AT THE {{ meeting.type | upper }} HELD ON "
                       "{{ meeting.date | long_date | upper }} AT {{ meeting.venue | upper }}"),
             ("gap", ""),
             ("just", "“RESOLVED THAT pursuant to Section 180(1)(c) and other applicable provisions, if any, "
                      "of the Companies Act, 2013 and the rules made thereunder (including any statutory "
                      "modification or re-enactment thereof for the time being in force), the consent of the "
                      "members of the Company be and is hereby accorded to the Board of Directors of the Company "
                      "to borrow from time to time any sum or sums of money, which together with the moneys "
                      "already borrowed by the Company (apart from temporary loans obtained or to be obtained "
                      "from the Company’s bankers in the ordinary course of business) may exceed the aggregate "
                      "of the paid-up share capital, free reserves and securities premium of the Company, provided "
                      "that the total amount so borrowed and outstanding at any point of time shall not exceed "
                      "{{ custom.borrowing_limit | rupees }} ({{ custom.borrowing_limit | inr_words }})."),
             ("just", "RESOLVED FURTHER THAT the Board of Directors of the Company be and is hereby authorised to "
                      "do all such acts, deeds, matters and things and to execute all such documents as may be "
                      "necessary, proper or expedient to give effect to this resolution.”"),
             *CTC_FOOT,
         ]),
    dict(title="Consent to Act as Director - Letter", category="Incorporation", doc_type="Consent",
         tags="consent director appointment 152 DIR-2", law_ref="Companies Act 2013 s.152(5)",
         applies_to="Companies",
         blocks=[
             ("right", "Date: {{ doc.date | long_date }}"),
             ("p", "To,"),
             ("p", "The Board of Directors"),
             ("p", "{{ entity.name }}"),
             ("p", "{{ entity.registered_office }}"),
             ("gap", ""),
             ("u", "Sub: Consent to act as a Director"),
             ("p", "Dear Sir/Madam,"),
             ("just", "I, {{ signatory.name }}, {{ signatory.gender | son_daughter }} of {{ signatory.father_name }}, residing at "
                      "{{ signatory.address }}, holding Director Identification Number (DIN) "
                      "{{ signatory.din }}, hereby give my consent to act as a Director of {{ entity.name }} "
                      "pursuant to Section 152(5) of the Companies Act, 2013, and certify that I am not "
                      "disqualified to become a director under the Companies Act, 2013."),
             ("just", "I enclose herewith my consent in Form DIR-2 along with the required particulars."),
             ("gap", ""),
             ("p", "Yours faithfully,"),
             ("gap", ""), ("gap", ""),
             ("p", "{{ signatory.name }}"),
             ("p", "DIN: {{ signatory.din }}"),
             ("p", "Place: {{ doc.place }}"),
         ]),
    dict(title="Declaration of Non-Disqualification s.164", category="Board Meetings", doc_type="Declaration",
         tags="DIR-8 164 disqualification declaration director", law_ref="Companies Act 2013 s.164(2)",
         applies_to="Companies",
         blocks=[
             ("right", "Date: {{ doc.date | long_date }}"),
             ("p", "To,"),
             ("p", "The Board of Directors"),
             ("p", "{{ entity.name }}"),
             ("p", "{{ entity.registered_office }}"),
             ("gap", ""),
             ("u", "Sub: Declaration under Section 164 of the Companies Act, 2013"),
             ("just", "I, {{ signatory.name }}, holding DIN {{ signatory.din }}, a Director of {{ entity.name }}, "
                      "hereby declare that I am not disqualified from being appointed or from continuing as a "
                      "Director in terms of Section 164 of the Companies Act, 2013. I enclose my intimation in "
                      "Form DIR-8 for the financial year {{ doc.date | fy }}."),
             ("gap", ""),
             ("p", "{{ signatory.name }}"),
             ("p", "DIN: {{ signatory.din }}"),
             ("p", "Place: {{ doc.place }}"),
         ]),
    dict(title="MBP-1 Covering Letter (Disclosure of Interest)", category="Board Meetings", doc_type="Covering Letter",
         tags="MBP-1 184 disclosure interest", law_ref="Companies Act 2013 s.184(1)", applies_to="Companies",
         blocks=[
             ("right", "Date: {{ doc.date | long_date }}"),
             ("p", "To,"),
             ("p", "The Board of Directors"),
             ("p", "{{ entity.name }}"),
             ("p", "{{ entity.registered_office }}"),
             ("gap", ""),
             ("u", "Sub: Disclosure of interest under Section 184(1) of the Companies Act, 2013"),
             ("just", "I, {{ signatory.name }} (DIN: {{ signatory.din }}), a Director of the Company, hereby give "
                      "notice of my concern or interest in other companies, bodies corporate, firms or other "
                      "associations of individuals for the financial year {{ doc.date | fy }}, in Form MBP-1 "
                      "enclosed herewith."),
             ("gap", ""),
             ("p", "{{ signatory.name }}"),
             ("p", "{{ signatory.designation }}"),
             ("p", "Place: {{ doc.place }}"),
         ]),
    dict(title="Covering Letter to IFSCA", category="IFSCA", doc_type="Covering Letter",
         tags="IFSCA submission covering letter GIFT", law_ref="IFSCA", applies_to="IFSC units",
         blocks=[
             ("right", "Date: {{ doc.date | long_date }}"),
             ("p", "{%if doc.ref_no %}Ref. No.: {{ doc.ref_no }}{%endif%}"),
             ("p", "To,"),
             ("p", "{{ custom.authority_officer or 'The Chief General Manager' }}"),
             ("p", "{{ custom.authority_department }}"),
             ("p", "International Financial Services Centres Authority"),
             ("p", "GIFT City, Gandhinagar, Gujarat"),
             ("gap", ""),
             ("u", "Sub: {{ custom.subject }} – {{ entity.name }}{%if entity.ifsca_reg_no %} "
                   "(Registration No. {{ entity.ifsca_reg_no }}){%endif%}"),
             ("p", "Dear Sir/Madam,"),
             ("just", "We, {{ entity.name }}, having our {{ 'office' if not entity.registered_office else "
                      "'registered office' }} at {{ entity.registered_office }}, hereby submit {{ custom.submission }} "
                      "for your kind consideration."),
             ("just", "{{ custom.body_paragraph }}"),
             ("just", "We request you to kindly take the same on record. We shall be pleased to furnish any further "
                      "information or clarification that may be required."),
             ("p", "Thanking you,"),
             *SIGN_COMPANY,
             ("p", "Encl.: {{ custom.enclosures }}"),
         ]),
    dict(title="Engagement Letter - RRBP Advisors", category="General Correspondence", doc_type="Letter",
         tags="engagement letter fee proposal rrbp", law_ref="", applies_to="All",
         default_layout="firm",
         blocks=[
             ("right", "Date: {{ doc.date | long_date }}"),
             ("p", "To,"),
             ("p", "The Board of Directors"),
             ("p", "{{ entity.name }}"),
             ("p", "{{ entity.registered_office }}"),
             ("gap", ""),
             ("u", "Sub: Engagement for {{ custom.scope_title }}"),
             ("p", "Dear Sir/Madam,"),
             ("just", "We thank you for the opportunity to assist {{ entity.name }} (“the Company”). "
                      "This letter sets out the scope of our engagement, our fees and the terms on which RRBP "
                      "Advisors will provide its services."),
             ("bold", "1. Scope of work"),
             ("just", "{{ custom.scope_detail }}"),
             ("bold", "2. Professional fees"),
             ("just", "Our professional fee for the above scope is {{ custom.fee | rupees }} "
                      "({{ custom.fee | inr_words }}), plus applicable GST and out-of-pocket expenses at actuals. "
                      "Government and regulatory fees will be paid by the Company directly."),
             ("bold", "3. Information required"),
             ("just", "The Company will provide complete and accurate information and documents in time. Our "
                      "work relies on the information so provided."),
             ("just", "Kindly sign and return a copy of this letter as your acceptance of these terms."),
             ("gap", ""),
             ("p", "For RRBP Advisors"),
             ("gap", ""), ("gap", ""),
             ("p", "{{ custom.partner_name or 'Bharat Prajapat' }}"),
             ("p", "Partner"),
             ("p", "www.rrbp.in | cs@rrbp.in"),
             ("gap", ""),
             ("bold", "Accepted for and on behalf of {{ entity.name }}"),
             ("gap", ""),
             ("p", "Name: ____________________   Designation: ____________________   Date: __________"),
         ]),
]

RAW_SAMPLE = [
    ("title", "CERTIFIED TRUE COPY OF THE RESOLUTION PASSED BY THE BOARD OF DIRECTORS OF SUNRISE "
              "FINTECH IFSC PRIVATE LIMITED AT ITS 4th MEETING HELD ON 15TH SEPTEMBER, 2026 AT 11:00 A.M. AT "
              "THE REGISTERED OFFICE OF THE COMPANY"),
    ("gap", ""),
    ("just", "Sunrise Fintech IFSC Private Limited (CIN: U66190GJ2024PTC151234), having its registered office at "
             "Unit 305, Brigade International Financial Centre, GIFT SEZ, GIFT City, Gandhinagar - 382355"),
    ("just", "“RESOLVED THAT pursuant to Section 179(3)(d) of the Companies Act, 2013, the consent of the Board "
             "be and is hereby accorded to borrow a sum not exceeding Rs. 50,00,000 (Rupees Fifty Lakh only) from "
             "Axis Bank Limited, GIFT City Branch, on such terms as may be agreed."),
    ("just", "RESOLVED FURTHER THAT Mr. Anil Kumar Sharma (DIN: 09876543) and Ms. Kavita Desai (DIN: 08765432), "
             "Directors of the Company, be and are hereby severally authorised to sign the loan documents and to "
             "do all acts necessary to give effect to this resolution.”"),
    ("gap", ""),
    ("bold", "CERTIFIED TRUE COPY"),
    ("bold", "For Sunrise Fintech IFSC Private Limited"),
    ("gap", ""),
    ("p", "Anil Kumar Sharma"),
    ("p", "Director"),
    ("p", "DIN: 09876543"),
    ("p", "PAN: ABCPS1234K"),
    ("p", "Email: anil.sharma@sunrisefintech.in | Mobile: +91 9876543210"),
    ("p", "Place: GIFT City    Date: 15/09/2026"),
]


def seed(db) -> None:
    if db.get_setting("seeded") == "1":
        return
    tmp = paths.sub("tmp")
    # letterheads
    firm = layout.build_firm_letterhead(tmp / "rrbp_letterhead.docx")
    db.add_letterhead("RRBP Advisors letterhead", firm, None, 1)
    generic = layout.build_generic_client_letterhead(tmp / "generic_client_letterhead.docx")
    db.add_letterhead("Generic client letterhead (auto-filled)", generic, None, 0)
    # starter templates
    for spec in STARTERS:
        out = tmp / (spec["title"].replace("/", "-") + ".docx")
        build(spec["blocks"], out)
        meta = {k: spec[k] for k in ("title", "category", "doc_type", "tags", "law_ref", "applies_to")}
        meta["status"] = "Approved"
        tid = db.add_template(meta, out, "Starter template from RRBP DocGen - review wording before use",
                              templater.plain_text(out))
        db.update_template_meta(tid, {**meta, "law_review": 1})
        if spec.get("default_layout"):
            db.set_setting(f"template_layout_{tid}", spec["default_layout"])
    db.save_pack("Board Meeting Pack", [t["id"] for t in db.templates()
                                         if t["title"] in ("Notice of Board Meeting", "Agenda for Board Meeting",
                                                           "Attendance Sheet - Board Meeting")])
    # demo client
    eid = db.save_entity(dict(
        name="Demo Fintech IFSC Private Limited", short_name="Demo Fintech", type="IFSC Unit (Company)",
        cin="U66190GJ2025PTC000001", pan="AABCD1234E", registered_office="Unit 101, Demo Tower, GIFT SEZ, "
        "GIFT City, Gandhinagar, Gujarat - 382355", email="compliance@demofintech.example",
        phone="079 0000 0000", incorporation_date="2025-04-01", authorised_capital="1000000",
        paid_up_capital="500000", roc="RoC Ahmedabad", ifsca_reg_no="IFSCA/DEMO/2025-26/0001",
        notes="Demo client created on first run. Delete when you add real clients."))
    people = [("Rakesh Mehta", "01234567", "M", "Managing Director", "Suresh Mehta"),
              ("Priya Shah", "07654321", "F", "Director", "Mahesh Shah"),
              ("Neha Patel", "", "F", "Company Secretary", "Dinesh Patel")]
    for name, din, g, role, father in people:
        pid = db.save_person(dict(name=name, din=din, gender=g, nationality="Indian", father_name=father,
                                  address="Ahmedabad, Gujarat"))
        db.link_person(eid, pid, role, role, "2025-04-01")
    db.save_meeting(dict(entity_id=eid, type="Board Meeting", number="3rd", date="2026-10-20",
                         time="11:00 A.M.", venue="the Registered Office of the Company", mode="In person",
                         chairperson="Rakesh Mehta"))
    # raw sample for Template Studio
    samples = paths.sub("samples")
    build(RAW_SAMPLE, samples / "Sample - Board Resolution Borrowing (raw).docx")
    db.set_setting("seeded", "1")
    db.audit("seed", "starter templates, letterheads and demo client created")
