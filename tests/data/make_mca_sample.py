"""Builds tests/data/mca_master_sample.pdf: a FICTIONAL company laid out like the MCA 'View Company Master Data'
page saved as PDF (label/value columns, a director's name wrapped over three lines). No real client data.
Run: python tests/data/make_mca_sample.py"""
from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

OUT = Path(__file__).with_name("mca_master_sample.pdf")
ROWS = [("CIN", "U55100GJ2021PTC123456"), ("Company Name", "SUNRISE DEMO TRADING PRIVATE LIMITED"),
        ("ROC Name", "ROC Ahmedabad"), ("Registration Number", "123456"), ("Date of Incorporation", "01/12/2021"),
        ("Email Id", "sunrisedemo[at]example[dot]com"),
        ("Registered Address", ["Unit No. 12, Demo Towers, Near Demo Circle, Navrangpura, Sec,",
                                "tor 9, Ahmedabad, Gujarat, India, 380009"]),
        (["Address at which the books of account are to be", "maintained"], "-"),
        ("Listed in Stock Exchange(s) (Y/N)", "No"), ("Category of Company", "Company limited by shares"),
        ("Subcategory of the Company", "Non-government company"), ("Class of Company", "Private"),
        ("ACTIVE compliance", "-"), ("Authorised Capital (Rs)", "1,00,000"), ("Paid up Capital (Rs)", "1,00,000"),
        ("Date of last AGM", "30/09/2025"), ("Date of Balance Sheet", "31/03/2025"), ("Company Status", "Active"),
        ("Small Company", "Yes")]


def main():
    c = canvas.Canvas(str(OUT), pagesize=A4)
    w, h = A4
    c.setFont("Helvetica", 7)
    c.drawString(20, h - 20, "29/09/2026, 10:57")
    c.drawString(250, h - 20, "Ministry Of Corporate Affairs - MCA Services")
    c.setFont("Helvetica-Bold", 11)
    c.drawString(200, h - 45, "Ministry Of Corporate Affairs")
    c.setFont("Helvetica-Bold", 10)
    c.drawString(30, h - 80, "Company Information")
    c.setFont("Helvetica", 8)
    y = h - 105
    for label, value in ROWS:
        labels = label if isinstance(label, list) else [label]
        values = value if isinstance(value, list) else [value]
        for i in range(max(len(labels), len(values))):
            if i < len(labels):
                c.drawString(40, y, labels[i])
            if i < len(values):
                c.drawString(230, y, values[i])
            y -= 11
        y -= 9
    y -= 10
    c.setFont("Helvetica-Bold", 9)
    c.drawString(40, y, "Jurisdiction")
    c.setFont("Helvetica", 8)
    y -= 20
    for label, value in (("ROC (name and office)", "ROC Ahmedabad"), ("RD (name and Region)", "RD Ahmedabad, North Western Region")):
        c.drawString(40, y, label)
        c.drawString(230, y, value)
        y -= 20
    y -= 15
    c.setFont("Helvetica-Bold", 10)
    c.drawString(30, y, "Index of Charges")
    c.setFont("Helvetica", 8)
    c.drawString(40, y - 25, "No Records Found")
    c.showPage()
    c.setFont("Helvetica", 7)
    c.drawString(20, h - 20, "29/09/2026, 10:57")
    c.drawString(250, h - 20, "Ministry Of Corporate Affairs - MCA Services")
    c.setFont("Helvetica-Bold", 10)
    c.drawString(30, h - 45, "Director/Signatory Details")
    c.setFont("Helvetica", 8)
    cols = [40, 90, 170, 250, 330, 400, 470, 530]
    heads = ["Sr.", "DIN/PAN", "Name", "Designation", "Category", "Date of", "Cessation", "Signatory"]
    heads2 = ["No", "", "", "", "", "Appointment", "Date", ""]
    y = h - 80
    for x, t in zip(cols, heads):
        c.drawString(x, y, t)
    for x, t in zip(cols, heads2):
        if t:
            c.drawString(x, y - 10, t)
    y -= 30
    people = [("1", "05551231", ["ARJUN MEHTA"], "Director", "Promoter", "01/12/2021"),
              ("2", "05551232", ["NEHA MEHTA"], "Director", "Promoter", "01/12/2021"),
              ("3", "05551230", ["KARANKUMAR", "BHARATBHAI", "DESAI"], "Director", "Professional", "06/10/2022")]
    for sr, din, name, des, cat, appt in people:
        if len(name) > 1:
            c.drawString(cols[2], y + 10, name[0])
            mid = name[1]
        else:
            mid = name[0]
        for x, t in zip(cols, [sr, din, mid, des, cat, appt, "-", "Yes"]):
            c.drawString(x, y, t)
        if len(name) > 2:
            c.drawString(cols[2], y - 10, name[2])
        y -= 35
    c.save()
    print("written", OUT)


if __name__ == "__main__":
    main()
