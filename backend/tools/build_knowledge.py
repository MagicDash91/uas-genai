"""Generate the RAG knowledge base: 3 PDF documents + 1 PowerPoint deck in knowledge/.

The company "PT Nusantara Telekomunikasi" and its policies are FICTIONAL, written for this course
project. The numbers in the Q3 review deck are computed from the real IBM Telco Customer Churn
dataset in data/telco_churn.csv, so the deck and the database always agree.

Usage:  python backend/tools/build_knowledge.py
"""
import sys
from pathlib import Path

import pandas as pd
from pptx import Presentation
from pptx.util import Inches, Pt
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.platypus import ListFlowable, ListItem, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "knowledge"
COMPANY = "PT Nusantara Telekomunikasi (fictional)"

# ----------------------------------------------------------------------------- PDF helpers
_ss = getSampleStyleSheet()
H1, H2, BODY = _ss["Title"], _ss["Heading2"], _ss["BodyText"]


def _table(rows: list[list[str]], widths: list[float] | None = None) -> Table:
    cell = _ss["BodyText"].clone("cell", fontSize=8.5, leading=10.5)
    data = [[Paragraph(str(c), cell) for c in r] for r in rows]
    t = Table(data, colWidths=[w * cm for w in widths] if widths else None, repeatRows=1)
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1e3a5f")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#9aa5b1")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ]))
    return t


def build_pdf(path: Path, title: str, subtitle: str, sections: list[tuple[str, list]]) -> None:
    story = [Paragraph(title, H1), Paragraph(subtitle, BODY), Spacer(1, 0.4 * cm)]
    for heading, blocks in sections:
        story.append(Paragraph(heading, H2))
        for b in blocks:
            if isinstance(b, str):
                story.append(Paragraph(b, BODY))
            elif isinstance(b, tuple) and b[0] == "bullets":
                story.append(ListFlowable([ListItem(Paragraph(x, BODY)) for x in b[1]], bulletType="bullet"))
            elif isinstance(b, tuple) and b[0] == "table":
                story.append(_table(b[1], b[2] if len(b) > 2 else None))
            story.append(Spacer(1, 0.2 * cm))
    SimpleDocTemplate(str(path), pagesize=A4, title=title, author=COMPANY,
                      leftMargin=2 * cm, rightMargin=2 * cm).build(story)


# ----------------------------------------------------------------------------- 1. data dictionary
def data_dictionary() -> None:
    cols = [
        ["Column (database)", "Source column", "Type / values", "Meaning"],
        ["customer_id", "customerID", "text, unique", "Anonymous customer identifier, e.g. 7590-VHVEG. Not personal data."],
        ["gender", "gender", "Male / Female", "Customer gender."],
        ["senior_citizen", "SeniorCitizen", "0 / 1", "1 = customer is 65 or older."],
        ["partner", "Partner", "Yes / No", "Customer has a partner (spouse)."],
        ["dependents", "Dependents", "Yes / No", "Customer has dependents (children, parents)."],
        ["tenure_months", "tenure", "integer 0-72", "Number of months the customer has stayed with the company."],
        ["tenure_group", "(derived)", "0-12, 13-24, 25-48, 49-72", "Tenure band used in all retention reports."],
        ["phone_service", "PhoneService", "Yes / No", "Has a phone line."],
        ["multiple_lines", "MultipleLines", "Yes / No / No phone service", "Has more than one phone line."],
        ["internet_service", "InternetService", "DSL / Fiber optic / No", "Type of internet subscription."],
        ["online_security", "OnlineSecurity", "Yes / No / No internet service", "Online security add-on."],
        ["online_backup", "OnlineBackup", "Yes / No / No internet service", "Online backup add-on."],
        ["device_protection", "DeviceProtection", "Yes / No / No internet service", "Device protection add-on."],
        ["tech_support", "TechSupport", "Yes / No / No internet service", "Premium technical support add-on."],
        ["streaming_tv", "StreamingTV", "Yes / No / No internet service", "Streams TV through the internet service."],
        ["streaming_movies", "StreamingMovies", "Yes / No / No internet service", "Streams movies."],
        ["contract", "Contract", "Month-to-month / One year / Two year", "Contract term."],
        ["paperless_billing", "PaperlessBilling", "Yes / No", "Receives bills electronically."],
        ["payment_method", "PaymentMethod", "Electronic check / Mailed check / Bank transfer (automatic) / "
                                            "Credit card (automatic)", "How the customer pays."],
        ["monthly_charges", "MonthlyCharges", "decimal, USD", "Amount currently billed per month."],
        ["total_charges", "TotalCharges", "decimal, USD, may be NULL", "Total billed over the whole tenure."],
        ["churn", "Churn", "Yes / No", "Customer left within the last month (the target variable)."],
        ["churned", "(derived)", "0 / 1", "Numeric version of churn, used to compute churn rates with AVG()."],
    ]
    build_pdf(
        OUT / "01_Data_Dictionary_Telco_Churn.pdf",
        "Data Dictionary - Customer Churn Dataset",
        f"{COMPANY} - Customer Analytics Team. Document code CA-DD-01, version 2.1. "
        "Describes the customer churn table used by the Churn Analysis Copilot.",
        [
            ("1. Purpose and source", [
                "This dictionary describes the customer table used for churn analysis. The data is the public IBM "
                "Telco Customer Churn sample: 7,043 residential customers of a telecom provider, one row per "
                "customer, observed at the end of a quarter. Each row shows the services the customer has, account "
                "information (tenure, contract, billing, charges) and whether the customer churned in the last month.",
                "In the database the table is called <b>customers</b>. Column names are converted to snake_case "
                "and two helper columns are added: <b>churned</b> (1 if churn = 'Yes', else 0) and "
                "<b>tenure_group</b>. All money amounts are in US dollars (USD) per the source data.",
            ]),
            ("2. Column reference", [("table", cols, [3.4, 3.0, 4.2, 6.4])]),
            ("3. Data quality rules", [
                ("bullets", [
                    "<b>DQ-1 Blank total charges:</b> 11 customers have tenure_months = 0 and a blank TotalCharges in "
                    "the source file. They are brand-new customers who have not received a first bill. In the "
                    "database total_charges is NULL for them. Exclude them from total-revenue sums, but keep them in "
                    "customer counts and churn rates.",
                    "<b>DQ-2 Service dependency:</b> the value 'No internet service' in online_security, online_backup, "
                    "device_protection, tech_support, streaming_tv and streaming_movies means the customer has no "
                    "internet subscription at all; treat it as a separate category, not as 'No'.",
                    "<b>DQ-3 Phone dependency:</b> 'No phone service' in multiple_lines means the customer has no phone line.",
                    "<b>DQ-4 Uniqueness:</b> customer_id must be unique. Duplicate IDs in a monthly extract must be "
                    "escalated to the data engineering team before any report is published.",
                    "<b>DQ-5 Range checks:</b> tenure_months must be between 0 and 72 and monthly_charges between "
                    "18 and 120 USD; values outside these ranges are flagged as data errors.",
                ]),
            ]),
            ("4. How to compute common measures", [
                "Churn rate of any segment = AVG(churned) * 100, e.g. "
                "SELECT contract, ROUND(AVG(churned)*100, 2) AS churn_rate_pct FROM customers GROUP BY contract.",
                "Monthly recurring revenue (MRR) lost to churn = SUM(monthly_charges) WHERE churn = 'Yes'.",
                "Active customers are rows with churn = 'No'; only active customers are scored for churn risk.",
            ]),
            ("5. Glossary (Indonesian / English)", [
                ("table", [
                    ["Bahasa Indonesia", "English", "Note"],
                    ["Pelanggan berhenti / churn", "Churn", "Customer cancels the service"],
                    ["Masa berlangganan", "Tenure", "Months as a customer"],
                    ["Tagihan bulanan", "Monthly charges", "USD per month"],
                    ["Kontrak bulanan", "Month-to-month contract", "No commitment"],
                    ["Pembayaran otomatis", "Automatic payment (autopay)", "Bank transfer or credit card"],
                    ["Tingkat retensi", "Retention rate", "100% - churn rate"],
                ], [5, 5, 7]),
            ]),
        ],
    )


# ----------------------------------------------------------------------------- 2. KPI handbook
def kpi_handbook() -> None:
    build_pdf(
        OUT / "02_KPI_Handbook_Customer_Retention.pdf",
        "KPI Handbook - Customer Retention",
        f"{COMPANY} - Commercial Excellence Division. Document code CA-KPI-02, version 3.0. "
        "Official definitions and targets for retention reporting.",
        [
            ("1. Churn rate", [
                "<b>Definition:</b> the share of customers who cancelled their service in the period. For the "
                "quarterly snapshot dataset: churn rate = number of customers with churn = 'Yes' divided by all "
                "customers in the snapshot, times 100. Always report it with one or two decimals and the customer "
                "count it is based on.",
                "<b>Retention rate</b> = 100% - churn rate.",
                "<b>Corporate target:</b> overall churn rate at or below <b>20%</b> by the end of next fiscal year. "
                "Segment targets: month-to-month contracts at or below 35%; early-life churn (tenure 0-12 months) at "
                "or below 30%; fiber optic customers at or below 30%.",
            ]),
            ("2. Revenue KPIs", [
                ("bullets", [
                    "<b>ARPU (average revenue per user)</b> = AVG(monthly_charges) over the customers in scope.",
                    "<b>MRR lost to churn</b> = SUM(monthly_charges) of churned customers. This is the recurring "
                    "revenue lost each month because of the churn in the period.",
                    "<b>Annualized revenue lost</b> = MRR lost x 12.",
                    "<b>Revenue at risk</b> = SUM(monthly_charges x churn probability) over active customers, from "
                    "the churn risk model. Report it monthly and annualized.",
                    "<b>Customer lifetime value (CLV), simplified</b> = ARPU x expected lifetime in months, where "
                    "expected lifetime = 1 / monthly churn rate. Historical value of a customer = total_charges.",
                ]),
            ]),
            ("3. Segment analysis", [
                "<b>Segment lift</b> = segment churn rate / overall churn rate. A lift of 1.0 means average risk.",
                "A segment is classified as <b>high-risk</b> when its lift is at least <b>1.5</b> AND it contains at "
                "least <b>100 customers</b> (smaller segments are reported as 'watch list' because their rates are "
                "unstable). A segment with lift at or below 0.5 is classified as <b>loyal</b>.",
                "Standard segment dimensions, in this order of priority: contract, tenure_group, internet_service, "
                "payment_method, tech_support, online_security, senior_citizen, paperless_billing.",
                "<b>Early-life churn</b> = churn rate of customers with tenure_months between 0 and 12.",
            ]),
            ("4. Churn risk model", [
                "Customer-level churn probability is estimated with a logistic regression on all customer attributes "
                "(one-hot encoded categories, scaled numbers). Model quality is measured by ROC-AUC with 5-fold "
                "cross-validation: AUC of 0.80 or higher is <b>acceptable</b> for targeting; below 0.75 the model "
                "must not be used for campaign selection.",
                ("table", [
                    ["Risk tier", "Churn probability", "Action owner", "Contact SLA"],
                    ["High", "0.60 or higher", "Retention desk (outbound call)", "within 48 hours"],
                    ["Medium", "0.30 to below 0.60", "CRM automated campaign", "within 7 days"],
                    ["Low", "below 0.30", "No action, monitor monthly", "-"],
                ], [3, 4, 5.5, 4]),
            ]),
            ("5. Reporting rules", [
                ("bullets", [
                    "Every number in a churn report must come from the data warehouse or the model output; "
                    "estimates must be labelled as estimates.",
                    "Report churn rate together with the base size (n). Never compare segments with fewer than 100 "
                    "customers without a warning.",
                    "Monthly churn review deck is due on the 5th working day of each month; quarterly review deck "
                    "within 10 working days after quarter end.",
                ]),
            ]),
        ],
    )


# ----------------------------------------------------------------------------- 3. retention playbook
def playbook() -> None:
    plays = [
        ["Play", "Target segment", "Offer / action", "Success metric"],
        ["R1 Contract Upgrade", "Month-to-month customers with tenure of 3 months or more",
         "Offer a one-year contract with 15% discount on monthly charges for the first 3 months; "
         "two-year contract gets 20%.", "Upgrade rate of 12% or more of contacted customers"],
        ["R2 AutoPay Migration", "Customers paying by electronic check",
         "Move to bank transfer or credit card autopay; one-time USD 5 bill credit after the 2nd automatic "
         "payment.", "Migration rate of 25% or more within 60 days"],
        ["R3 Fiber Experience Care", "Fiber optic customers, especially month-to-month or with monthly charges "
         "above USD 90", "Proactive line-quality check, speed test and 3 months of free Tech Support.",
         "Churn of treated group 5 points below control group"],
        ["R4 Security & Support Bundle", "Internet customers without online_security or tech_support",
         "2-month free trial of the Online Security + Tech Support bundle, then 50% off for 4 months.",
         "Trial-to-paid conversion of 30% or more"],
        ["R5 Early-Life Onboarding", "New customers with tenure of 6 months or less",
         "Welcome call on day 7, satisfaction check on days 30 and 60, installation quality audit.",
         "Early-life churn below 30%"],
        ["R6 Senior Care", "senior_citizen = 1", "Dedicated priority hotline, option for printed bills, "
         "in-home setup support.", "Senior churn reduced by 5 points year-on-year"],
        ["R7 Win-Back", "Customers who churned in the last 90 days",
         "Win-back offer: first month free when they return on a one-year contract.", "Win-back rate of 8% or more"],
    ]
    build_pdf(
        OUT / "03_Retention_Playbook_and_SOP.pdf",
        "Retention Playbook & Churn Review SOP",
        f"{COMPANY} - Customer Retention Unit. Document code CR-SOP-03, version 1.4. "
        "Approved by the VP Commercial. Applies to all residential customers.",
        [
            ("1. Retention plays", [
                "Each churn driver found in the analysis is mapped to one standard retention play. Analysts must "
                "recommend plays by their code (R1-R7) so that the campaign team can execute them.",
                ("table", plays, [3.3, 4.2, 5.8, 3.7]),
            ]),
            ("2. Driver-to-play mapping", [
                ("bullets", [
                    "High churn on month-to-month contracts -> R1 Contract Upgrade.",
                    "High churn among electronic check payers -> R2 AutoPay Migration.",
                    "High churn on fiber optic internet -> R3 Fiber Experience Care, and escalate to Network "
                    "Operations if fiber churn exceeds 40%.",
                    "High churn among customers without online security or tech support -> R4 Security & Support Bundle.",
                    "High churn in the 0-12 month tenure group -> R5 Early-Life Onboarding.",
                    "High churn among senior citizens -> R6 Senior Care.",
                ]),
            ]),
            ("3. Budget and prioritisation rules", [
                "The maximum retention cost per customer is <b>2 x the customer's monthly charges</b>. Customers are "
                "prioritised by <b>expected revenue saved = churn probability x monthly charges x 12</b>. The monthly "
                "retention budget is capped at 3% of total MRR. Discount plays (R1, R7) need approval from the "
                "Commercial Manager when the discount exceeds 20%.",
            ]),
            ("4. SOP - Monthly churn review (CR-SOP-03.4)", [
                ("bullets", [
                    "<b>Step 1 - Data extraction:</b> the analyst extracts the customer snapshot on working day 1.",
                    "<b>Step 2 - Data quality checks:</b> run checks DQ-1 to DQ-5 from the Data Dictionary (CA-DD-01). "
                    "Stop and escalate to Data Engineering if duplicate customer IDs are found.",
                    "<b>Step 3 - KPI calculation:</b> compute churn rate, retention rate, ARPU, MRR lost and segment "
                    "lift per the KPI Handbook (CA-KPI-02).",
                    "<b>Step 4 - Driver analysis:</b> list all high-risk segments (lift of 1.5 or more, n of 100 or more).",
                    "<b>Step 5 - Risk scoring:</b> score active customers with the churn model; check AUC is at least 0.80.",
                    "<b>Step 6 - Action plan:</b> map each driver to a retention play and size the target list "
                    "within the budget cap.",
                    "<b>Step 7 - Report:</b> publish the review deck with an executive summary, key drivers, revenue "
                    "at risk, recommended plays and next steps by working day 5.",
                ]),
            ]),
            ("5. Escalation and data privacy", [
                "Customer-level lists may only contain customer_id and model scores; names and contact details are "
                "joined later inside the CRM by authorised staff. Lists must never be exported to personal devices "
                "or shared outside the company. Any request to sell, publish or share customer data externally must "
                "be refused and reported to the Data Protection Officer, in line with Indonesia's Personal Data "
                "Protection Law (UU PDP No. 27/2022).",
            ]),
        ],
    )


# ----------------------------------------------------------------------------- 4. Q3 review deck (PPTX)
def review_deck(df: pd.DataFrame) -> None:
    df = df.copy()
    df["churned"] = (df["Churn"] == "Yes").astype(int)
    n, overall = len(df), df["churned"].mean() * 100
    churned = df[df["churned"] == 1]
    mrr_lost = churned["MonthlyCharges"].sum()
    bins = pd.cut(df["tenure"], [-1, 12, 24, 48, 72], labels=["0-12", "13-24", "25-48", "49-72"])

    def by(col, series=None):
        g = df.groupby(series if series is not None else df[col], observed=True)["churned"].agg(["mean", "size"])
        return [(str(k), f"{v['mean'] * 100:.2f}%", f"{int(v['size']):,}") for k, v in g.iterrows()]

    prs = Presentation()
    prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)

    def slide(title: str, bullets: list[str] | None = None, table: list[tuple] | None = None,
              header: tuple | None = None, notes: str = "") -> None:
        s = prs.slides.add_slide(prs.slide_layouts[5])  # title only
        s.shapes.title.text = title
        top = Inches(1.5)
        if bullets:
            box = s.shapes.add_textbox(Inches(0.6), top, Inches(12), Inches(2.5 if table else 5.5)).text_frame
            box.word_wrap = True
            for i, b in enumerate(bullets):
                p = box.paragraphs[0] if i == 0 else box.add_paragraph()
                p.text = "• " + b
                p.font.size = Pt(18)
            top = Inches(2.6) if table else top
        if table:
            rows = [header] + table
            t = s.shapes.add_table(len(rows), len(header), Inches(0.6), top, Inches(9), Inches(0.4) * len(rows)).table
            for r, row in enumerate(rows):
                for c, val in enumerate(row):
                    t.cell(r, c).text = str(val)
                    t.cell(r, c).text_frame.paragraphs[0].font.size = Pt(14)
        if notes:
            s.notes_slide.notes_text_frame.text = notes

    s = prs.slides.add_slide(prs.slide_layouts[0])
    s.shapes.title.text = "Q3 Customer Churn Review"
    s.placeholders[1].text = f"{COMPANY} - Customer Analytics Team\nQuarterly review based on {n:,} customers"

    slide("1. Executive summary", [
        f"Overall churn rate this quarter: {overall:.2f}% ({len(churned):,} of {n:,} customers) - well above the 20% target.",
        f"MRR lost to churn: USD {mrr_lost:,.2f} per month (USD {mrr_lost * 12:,.2f} annualized).",
        "Churn is concentrated in month-to-month contracts, fiber optic internet, electronic check payers and "
        "customers in their first 12 months.",
        "Decision: launch plays R1, R2, R3 and R5 next quarter; review results in the Q4 deck.",
    ], notes="Speaker notes: emphasise that the overall churn rate is far from the corporate target of 20%.")
    slide("2. Churn by contract type", ["Month-to-month customers churn far more than customers on 1- or 2-year contracts."],
          by("Contract"), ("Contract", "Churn rate", "Customers"))
    slide("3. Churn by tenure group", ["Early-life churn (0-12 months) is the largest single risk window."],
          by(None, bins), ("Tenure group (months)", "Churn rate", "Customers"))
    slide("4. Churn by internet service", ["Fiber optic customers churn the most despite paying the highest prices."],
          by("InternetService"), ("Internet service", "Churn rate", "Customers"))
    slide("5. Churn by payment method", ["Electronic check payers churn about three times more than autopay customers."],
          by("PaymentMethod"), ("Payment method", "Churn rate", "Customers"))
    slide("6. Add-on services", ["Customers without Tech Support or Online Security churn much more often."],
          [("Tech support: " + k, r, c) for k, r, c in by("TechSupport")]
          + [("Online security: " + k, r, c) for k, r, c in by("OnlineSecurity")],
          ("Segment", "Churn rate", "Customers"))
    slide("7. Actions agreed for next quarter", [
        "R1 Contract Upgrade for month-to-month customers with tenure of 3+ months (owner: CRM team).",
        "R2 AutoPay Migration for electronic check payers (owner: Billing).",
        "R3 Fiber Experience Care with Network Operations; escalate because fiber churn is above 40%.",
        "R5 Early-Life Onboarding for all new customers (owner: Customer Care).",
        "Build the churn risk model and contact high-risk customers (probability 0.60+) within 48 hours.",
    ])
    slide("8. Next steps and owners", [
        "Customer Analytics: monthly churn review by working day 5, model AUC check (target 0.80+).",
        "Retention Unit: campaign tracking with a 10% control group for every play.",
        "Next review: Q4 churn review deck, with the impact of plays R1, R2, R3 and R5.",
    ])
    prs.save(OUT / "04_Q3_Churn_Review_Deck.pptx")


def main() -> None:
    OUT.mkdir(exist_ok=True)
    df = pd.read_csv(ROOT / "data" / "telco_churn.csv")
    data_dictionary()
    kpi_handbook()
    playbook()
    review_deck(df)
    for p in sorted(OUT.iterdir()):
        print(f"{p.stat().st_size:>8,} bytes  {p.name}")


if __name__ == "__main__":
    sys.exit(main())
