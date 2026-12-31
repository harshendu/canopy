"""The demo dataset — a fictional **online retailer** (generic e-commerce; no real brand).

Five initiatives anyone who has shopped online will recognise:

  * **Checkout Modernization** — a one-page checkout on top of a payments-platform migration
    (tokenized cards, 3-D Secure) that has to land before the peak code freeze.
  * **Search & Discovery** — search relevance (typo tolerance, facets, learning-to-rank) and
    personalized recommendations.
  * **Delivery Promise** — real-time inventory and a delivery date shoppers can trust, with one
    tracking page for every carrier.
  * **Marketplace Launch** — self-serve onboarding and payouts for third-party sellers.
  * **Holiday Peak Readiness** — load tests, a checkout waiting room and storefront
    performance before the busiest weeks of the year.

Two teams own the work — **Shopping Experience** and **Commerce Operations** — each with pods,
a director and a manager. Every initiative has a lead team (technical / product / design, plus
a manager seat on the peak programme) and every project one owner; a CTO and a CPO sit above.
Ten projects (two per initiative, defined in ``ecommerce_projects.py``) are fully populated,
with cross-project hand-offs, over-allocations, a baseline with variance on the flagship, a
what-if scenario per initiative and leadership notes. Every login, link and repository is
fictional (``example.com`` domains). Pure data; the generic loader turns it into rows.
"""

from __future__ import annotations

from app.models.base import UserFunction, UserRole
from app.services.seed.catalog import (
    Dataset,
    DemoAvailability,
    DemoConnection,
    DemoEngineer,
    DemoUser,
    DocSpec,
    FeatureMoveSpec,
    FeatureSpec,
    InitiativeSpec,
    KnowledgeEntrySpec,
    KnowledgePushSpec,
    LeadershipNoteSpec,
    LearningSuiteSpec,
    OutcomeSpec,
    ProfileSpec,
    ProposalItemSpec,
    ProposalSpec,
    PullRequestSpec,
    ReviewNoteSpec,
    RiskSpec,
    RuleSpec,
    ScenarioAddedTask,
    ScenarioAllocSpec,
    ScenarioAvailSpec,
    ScenarioMilestonePull,
    ScenarioSpec,
    TeamSpec,
    WebhookSpec,
)
from app.services.seed.ecommerce_projects import KNOWLEDGE_SHEET, PROJECTS

_DOMAIN = "shop.example.com"
_WIKI = "https://wiki.example.com"
_DRIVE = "https://drive.google.com/file/d"


def _email(local: str) -> str:
    return f"{local}@{_DOMAIN}"


# --------------------------------------------------------------------------- #
# People — one login per role and per function (the shared password is DEMO_PASSWORD)
# --------------------------------------------------------------------------- #
USERS: tuple[DemoUser, ...] = (
    DemoUser(_email("admin"), "Dana Whitfield", UserRole.admin, UserFunction.management),
    # Executives (read-only logins with the leadership function).
    DemoUser(_email("elena"), "Elena Rossi", UserRole.viewer, UserFunction.leadership),
    DemoUser(_email("kwame"), "Kwame Mensah", UserRole.viewer, UserFunction.leadership),
    # Directors and engineering managers.
    DemoUser(_email("arjun"), "Arjun Mehta", UserRole.engineering_manager,
             UserFunction.management),
    DemoUser(_email("claire"), "Claire Dubois", UserRole.engineering_manager,
             UserFunction.management),
    DemoUser(_email("ben"), "Ben Ortiz", UserRole.engineering_manager, UserFunction.management),
    DemoUser(_email("hana"), "Hana Sato", UserRole.engineering_manager,
             UserFunction.management),
    DemoUser(_email("ingrid"), "Ingrid Larsen", UserRole.architect, UserFunction.architecture),
    # Initiative leads: technical, product and design (planner logins).
    DemoUser(_email("rahul"), "Rahul Verma", UserRole.architect, UserFunction.engineering),
    DemoUser(_email("tobias"), "Tobias Klein", UserRole.architect, UserFunction.engineering),
    DemoUser(_email("amina"), "Amina Diallo", UserRole.architect, UserFunction.engineering),
    DemoUser(_email("jakub"), "Jakub Novak", UserRole.architect, UserFunction.engineering),
    DemoUser(_email("sarah"), "Sarah Chen", UserRole.architect, UserFunction.product),
    DemoUser(_email("oliver"), "Oliver Grant", UserRole.architect, UserFunction.product),
    DemoUser(_email("lucia"), "Lucia Ferreira", UserRole.architect, UserFunction.design),
    DemoUser(_email("mira"), "Mira Patel", UserRole.architect, UserFunction.design),
    # Engineers.
    DemoUser(_email("priya"), "Priya Shah", UserRole.engineer, UserFunction.engineering),
    DemoUser(_email("leo"), "Leo Martins", UserRole.engineer, UserFunction.engineering),
    DemoUser(_email("nina"), "Nina Kowalski", UserRole.engineer, UserFunction.engineering),
    DemoUser(_email("sam"), "Sam Adeyemi", UserRole.engineer, UserFunction.engineering),
    DemoUser(_email("yara"), "Yara Haddad", UserRole.engineer, UserFunction.engineering),
    DemoUser(_email("victor"), "Victor Lindgren", UserRole.member, UserFunction.engineering),
    DemoUser(_email("felix"), "Felix Wagner", UserRole.viewer, UserFunction.product),
)

TEAM_ROLES: tuple[str, ...] = (
    "Architecture", "Management", "Product", "Design", "Backend", "Frontend", "Mobile",
    "Search & ML", "Data", "Platform / SRE", "Security", "QA", "Support",
)

ENGINEERS: tuple[DemoEngineer, ...] = (
    DemoEngineer("Arjun Mehta", "Director of Engineering, Shopping Experience",
                 ("management", "web"), "Asia/Kolkata", 20, "arjunmehta", "Management",
                 _email("arjun")),
    DemoEngineer("Claire Dubois", "Director of Engineering, Commerce Operations",
                 ("management", "operations"), "Europe/Paris", 20, "clairedubois",
                 "Management", _email("claire")),
    DemoEngineer("Ben Ortiz", "Engineering Manager, Checkout & Discovery",
                 ("management", "backend"), "America/Chicago", 20, "benortiz", "Management",
                 _email("ben")),
    DemoEngineer("Hana Sato", "Engineering Manager, Fulfilment & Platform",
                 ("management", "infra"), "Asia/Tokyo", 20, "hanasato", "Management",
                 _email("hana")),
    DemoEngineer("Ingrid Larsen", "Principal Architect",
                 ("architecture", "security", "distributed-systems"), "Europe/Oslo", 30,
                 "ingridlarsen", "Architecture", _email("ingrid")),
    DemoEngineer("Rahul Verma", "Staff Engineer, Checkout",
                 ("backend", "java", "payments"), "Asia/Kolkata", 36, "rahulverma", "Backend",
                 _email("rahul")),
    DemoEngineer("Tobias Klein", "Staff Engineer, Search & Discovery",
                 ("search", "backend", "relevance"), "Europe/Berlin", 36, "tobiasklein",
                 "Search & ML", _email("tobias")),
    DemoEngineer("Amina Diallo", "Staff Engineer, Fulfilment",
                 ("backend", "events", "logistics"), "Africa/Dakar", 36, "aminadiallo",
                 "Backend", _email("amina")),
    DemoEngineer("Jakub Novak", "Principal Engineer, Platform & Marketplace",
                 ("infra", "kubernetes", "go"), "Europe/Prague", 36, "jakubnovak",
                 "Platform / SRE", _email("jakub")),
    DemoEngineer("Sarah Chen", "Group Product Manager, Shopping Experience",
                 ("product", "analytics", "experimentation"), "America/Los_Angeles", 30,
                 "sarahchen", "Product", _email("sarah")),
    DemoEngineer("Oliver Grant", "Group Product Manager, Commerce Operations",
                 ("product", "marketplace", "logistics"), "Europe/London", 30, "olivergrant",
                 "Product", _email("oliver")),
    DemoEngineer("Lucia Ferreira", "Design Lead, Shopping Experience",
                 ("design", "research", "prototyping"), "Europe/Lisbon", 30, "luciaferreira",
                 "Design", _email("lucia")),
    DemoEngineer("Mira Patel", "Design Lead, Sellers & Operations",
                 ("design", "research", "service-design"), "Asia/Kolkata", 30, "mirapatel",
                 "Design", _email("mira")),
    DemoEngineer("Priya Shah", "Senior Backend Engineer, Payments",
                 ("backend", "payments", "pci"), "Europe/London", 40, "priyashah", "Backend",
                 _email("priya")),
    DemoEngineer("Leo Martins", "Frontend Engineer, Checkout",
                 ("frontend", "react", "typescript"), "America/Sao_Paulo", 40, "leomartins",
                 "Frontend", _email("leo")),
    DemoEngineer("Nina Kowalski", "Machine Learning Engineer",
                 ("ml", "python", "recommendations"), "Europe/Warsaw", 40, "ninakowalski",
                 "Search & ML", _email("nina")),
    DemoEngineer("Sam Adeyemi", "Site Reliability Engineer",
                 ("infra", "observability", "load-testing"), "Africa/Lagos", 40,
                 "samadeyemi", "Platform / SRE", _email("sam")),
    DemoEngineer("Yara Haddad", "Backend Engineer, Inventory",
                 ("backend", "events", "kafka"), "Asia/Dubai", 40, "yarahaddad", "Backend",
                 _email("yara")),
    DemoEngineer("Victor Lindgren", "Seller Support Engineer",
                 ("support", "sellers", "tooling"), "Europe/Stockholm", 32, "victorlindgren",
                 "Support", _email("victor")),
    # Team members without a demo login.
    DemoEngineer("Gabriel Silva", "Backend Engineer, Payments & Payouts",
                 ("backend", "payments", "ledger"), "America/Sao_Paulo", 40, "gabrielsilva",
                 "Backend"),
    DemoEngineer("Isabel Moreno", "Security Engineer",
                 ("security", "fraud", "compliance"), "Europe/Madrid", 40, "isabelmoreno",
                 "Security"),
    DemoEngineer("Ethan Wu", "Data Engineer",
                 ("data", "sql", "streaming"), "America/New_York", 40, "ethanwu", "Data"),
    DemoEngineer("Diego Ramos", "Senior Frontend Engineer, Storefront",
                 ("frontend", "performance", "react"), "America/Mexico_City", 40,
                 "diegoramos", "Frontend"),
    DemoEngineer("Chloe Martin", "Mobile Engineer",
                 ("mobile", "ios", "android"), "Europe/Paris", 40, "chloemartin", "Mobile"),
    DemoEngineer("Marco Bellini", "Backend Engineer, Delivery",
                 ("backend", "integrations", "logistics"), "Europe/Rome", 40,
                 "marcobellini", "Backend"),
    DemoEngineer("Kofi Boateng", "Senior Backend Engineer, Marketplace",
                 ("backend", "marketplace", "python"), "Africa/Accra", 40, "kofiboateng",
                 "Backend"),
    DemoEngineer("Ava Thompson", "Frontend Engineer, Marketplace",
                 ("frontend", "react", "accessibility"), "America/Toronto", 40,
                 "avathompson", "Frontend"),
    DemoEngineer("Fatou Ndiaye", "QA Engineer",
                 ("qa", "automation", "load-testing"), "Europe/Paris", 40, "fatoundiaye",
                 "QA"),
)

AVAILABILITY: tuple[DemoAvailability, ...] = (
    DemoAvailability("Priya Shah", 3, 4, 0.0, "Vacation"),
    DemoAvailability("Leo Martins", 5, 6, 0.0, "Vacation"),
    DemoAvailability("Sam Adeyemi", 2, 3, 0.6, "On-call rotation"),
    DemoAvailability("Yara Haddad", 5, 6, 0.0, "Vacation"),
    DemoAvailability("Isabel Moreno", 2, 3, 0.0, "Security conference"),
    DemoAvailability("Nina Kowalski", 4, 6, 0.5, "Conference and workshop"),
    DemoAvailability("Kofi Boateng", 1, 2, 0.5, "Seller onboarding workshops"),
    DemoAvailability("Marco Bellini", 0, 1, 0.5, "Carrier site visit"),
    DemoAvailability("Ben Ortiz", -4, 16, 0.5, "Split between management and delivery"),
    DemoAvailability("Hana Sato", -2, 12, 0.5, "Split between management and peak readiness"),
)

# Engineer-to-project allocations. Ethan (payments + inventory + payouts) and Diego
# (performance + tracking + search) are spread too thin → cross-project over-allocation alerts.
ALLOCATIONS: tuple[tuple[str, str, float], ...] = (
    ("Rahul Verma", "ONEPAGE", 60), ("Leo Martins", "ONEPAGE", 80),
    ("Priya Shah", "ONEPAGE", 40), ("Lucia Ferreira", "ONEPAGE", 20),
    ("Sarah Chen", "ONEPAGE", 20), ("Fatou Ndiaye", "ONEPAGE", 30),
    ("Priya Shah", "PAYMENTS", 60), ("Gabriel Silva", "PAYMENTS", 50),
    ("Ethan Wu", "PAYMENTS", 50), ("Isabel Moreno", "PAYMENTS", 20),
    ("Tobias Klein", "SEARCH", 60), ("Nina Kowalski", "SEARCH", 40),
    ("Diego Ramos", "SEARCH", 20),
    ("Nina Kowalski", "RECS", 60), ("Tobias Klein", "RECS", 30),
    ("Chloe Martin", "RECS", 50),
    ("Yara Haddad", "INVENTORY", 80), ("Ethan Wu", "INVENTORY", 40),
    ("Amina Diallo", "INVENTORY", 30),
    ("Marco Bellini", "TRACKING", 100), ("Amina Diallo", "TRACKING", 50),
    ("Diego Ramos", "TRACKING", 30), ("Chloe Martin", "TRACKING", 30),
    ("Kofi Boateng", "SELLERS", 80), ("Ava Thompson", "SELLERS", 70),
    ("Victor Lindgren", "SELLERS", 50), ("Mira Patel", "SELLERS", 20),
    ("Gabriel Silva", "PAYOUTS", 50), ("Ethan Wu", "PAYOUTS", 30),
    ("Sam Adeyemi", "PEAKSCALE", 60), ("Jakub Novak", "PEAKSCALE", 50),
    ("Fatou Ndiaye", "PEAKSCALE", 40), ("Hana Sato", "PEAKSCALE", 20),
    ("Diego Ramos", "PERF", 60), ("Sam Adeyemi", "PERF", 30), ("Ava Thompson", "PERF", 30),
)


# --------------------------------------------------------------------------- #
# Org — two teams, each owning a slice of the business, with pods and seats
# --------------------------------------------------------------------------- #
TEAMS: tuple[TeamSpec, ...] = (
    TeamSpec(
        "SHOP", "Shopping Experience",
        "Owns the shopper-facing journey: the storefront, search and recommendations, "
        "checkout and payments.",
        ("Storefront", "Checkout & Payments", "Search & Discovery"),
        directors=("Arjun Mehta",), managers=("Ben Ortiz",),
    ),
    TeamSpec(
        "OPS", "Commerce Operations",
        "Owns everything after the order and the platform underneath: inventory, delivery, "
        "the marketplace and site reliability.",
        ("Orders & Inventory", "Delivery", "Marketplace", "Platform"),
        directors=("Claire Dubois",), managers=("Hana Sato",),
        delivery_method="both",
    ),
)


# --------------------------------------------------------------------------- #
# Initiatives
# --------------------------------------------------------------------------- #
INITIATIVES: tuple[InitiativeSpec, ...] = (
    InitiativeSpec(
        "CHECKOUT", "Checkout Modernization",
        "Make checkout fast and forgiving: lift conversion to 3.5% and halve abandonment, on a "
        "payments platform we can grow with.",
        8, "Rahul Verma", ("checkout", "payments", "conversion"), "at_risk",
        "One-page checkout is in beta; the payments migration is the critical path and now "
        "lands after the peak code freeze.",
        outcomes=(
            OutcomeSpec("Lift checkout conversion", "checkout conversion rate", "%",
                        2.8, 3.5, 3.0, "on_track", "Sarah Chen"),
            OutcomeSpec("Halve checkout abandonment", "checkout abandonment rate", "%",
                        68.0, 34.0, 55.0, "at_risk", "Lucia Ferreira"),
        ),
        risks=(
            RiskSpec("Payment provider migration slips past the peak code freeze", "schedule",
                     "high", "high", "open", "Priya Shah",
                     "Pair a second engineer on tokenization; ship full refunds only.",
                     "Keep the current provider live through peak and cut over afterwards.",
                     target_weeks=2),
        ),
        docs=(
            DocSpec("prd", "Checkout Modernization — PRD", f"{_DRIVE}/doc-prd-checkout/view",
                    "drive"),
        ),
        leads=(("Rahul Verma", "technical"), ("Sarah Chen", "product"),
               ("Lucia Ferreira", "design")),
        team_key="SHOP",
    ),
    InitiativeSpec(
        "DISCOVERY", "Search & Discovery",
        "Help shoppers find what they want: raise search conversion to 5% and personalize the "
        "home page and product pages.",
        8, "Tobias Klein", ("search", "recommendations", "ml"), "on_track",
        "Typo tolerance validated; the ranking and recommendation models are in training.",
        outcomes=(
            OutcomeSpec("Raise search conversion", "search-to-purchase conversion", "%",
                        4.1, 5.0, 4.5, "on_track", "Sarah Chen"),
            OutcomeSpec("More revenue from recommendations",
                        "revenue share from recommendation clicks", "%",
                        3.0, 8.0, 4.0, "on_track", "Nina Kowalski"),
        ),
        risks=(
            RiskSpec("Relevance tuning regresses long-tail queries", "quality", "medium",
                     "medium", "mitigating", "Tobias Klein",
                     "Track long-tail queries as their own metric in every A/B test."),
        ),
        docs=(
            DocSpec("prd", "Search & Discovery strategy", f"{_WIKI}/discovery/strategy"),
        ),
        leads=(("Tobias Klein", "technical"), ("Sarah Chen", "product"),
               ("Lucia Ferreira", "design")),
        team_key="SHOP",
    ),
    InitiativeSpec(
        "DELIVERY", "Delivery Promise",
        "Show a delivery date shoppers can trust — met for 95% of orders — and cut 'where is "
        "my order' contacts by 40%.",
        6, "Amina Diallo", ("delivery", "inventory", "customer-experience"), "at_risk",
        "Real-time inventory is on track; carrier integrations missed their milestone and the "
        "delivery-date estimator waits on them.",
        outcomes=(
            OutcomeSpec("Accurate delivery promise", "promised delivery dates met", "%",
                        88.0, 95.0, 89.0, "at_risk", "Oliver Grant"),
            OutcomeSpec("Fewer 'where is my order' contacts",
                        "contacts per 1,000 orders", "contacts",
                        42.0, 25.0, 38.0, "on_track", "Victor Lindgren"),
        ),
        risks=(
            RiskSpec("Carrier tracking feeds are unreliable", "external", "high", "high",
                     "open", "Marco Bellini",
                     "Agree webhook feeds with the three largest carriers.",
                     "Fall back to carrier-reported estimates for the long tail.",
                     target_weeks=-1),  # overdue resolution
        ),
        docs=(
            DocSpec("architecture", "Fulfilment architecture overview",
                    f"{_WIKI}/operations/fulfilment-architecture"),
        ),
        leads=(("Amina Diallo", "technical"), ("Oliver Grant", "product"),
               ("Mira Patel", "design")),
        team_key="OPS",
    ),
    InitiativeSpec(
        "MARKETPLACE", "Marketplace Launch",
        "Open the catalog to third-party sellers: 200 sellers live and 10% of GMV from the "
        "marketplace within two quarters.",
        8, "Jakub Novak", ("marketplace", "sellers", "growth"), "on_track",
        "Seller beta complete; bulk upload and the first seller payout are next.",
        outcomes=(
            OutcomeSpec("Onboard marketplace sellers", "live sellers", "sellers",
                        0.0, 200.0, 35.0, "on_track", "Oliver Grant"),
            OutcomeSpec("Grow marketplace share of GMV", "marketplace share of GMV", "%",
                        0.0, 10.0, 1.5, "pending", "Oliver Grant", target_weeks=26),
        ),
        risks=(
            RiskSpec("Seller fraud and counterfeit listings", "security", "medium", "high",
                     "mitigating", "Isabel Moreno",
                     "Identity checks for every seller and a review queue for flagged "
                     "listings."),
        ),
        docs=(
            DocSpec("prd", "Marketplace business case", f"{_WIKI}/marketplace/business-case"),
        ),
        leads=(("Jakub Novak", "technical"), ("Oliver Grant", "product"),
               ("Mira Patel", "design")),
        team_key="OPS",
    ),
    InitiativeSpec(
        "PEAK", "Holiday Peak Readiness",
        "Get through the holiday peak with zero checkout downtime and fast pages at five times "
        "normal traffic.",
        5, "Jakub Novak", ("platform", "reliability", "peak"), "at_risk",
        "3x load test passed; the waiting room and the 5x test are tight against the code "
        "freeze.",
        outcomes=(
            OutcomeSpec("Zero checkout downtime during peak", "checkout downtime in peak week",
                        "min", 95.0, 0.0, 95.0, "pending", "Jakub Novak", target_weeks=7),
            OutcomeSpec("Fast pages under peak load", "p95 page load at 5x traffic", "s",
                        3.2, 1.5, 2.4, "at_risk", "Diego Ramos", target_weeks=6),
        ),
        risks=(
            RiskSpec("Peak traffic exceeds load-tested capacity", "technical", "medium",
                     "high", "mitigating", "Sam Adeyemi",
                     "Load test at 5x and keep the waiting room in reserve.",
                     "Lower the waiting-room threshold and pause marketing emails.",
                     target_weeks=4),
        ),
        docs=(
            DocSpec("runbook", "Peak readiness checklist", f"{_DRIVE}/doc-peak-checklist/view",
                    "drive"),
        ),
        leads=(("Jakub Novak", "technical"), ("Hana Sato", "manager")),
        team_key="OPS",
    ),
)


# Cross-project hand-offs inside one initiative (drive the cross-project critical path).
CROSS_PROJECT_HANDOFFS: tuple[tuple[tuple[str, str], tuple[str, str]], ...] = (
    (("PAYMENTS", "Card tokenization API"), ("ONEPAGE", "Integrate tokenized payments")),
    (("SEARCH", "Learning-to-rank model"), ("RECS", "Recommendations API")),
    (("INVENTORY", "Availability API"), ("TRACKING", "Delivery-date estimator")),
    (("SELLERS", "Seller KYC verification"), ("PAYOUTS", "Payout account setup")),
    (("PERF", "Edge caching for product pages"), ("PEAKSCALE", "Load test at 5x")),
)

# Each scenario is a faithful clone of its initiative's live plan with a coherent set of edits
# layered on, so Compare / Capacity / Gantt / Milestones all show a real delta against live.
SCENARIOS: tuple[ScenarioSpec, ...] = (
    ScenarioSpec(
        "CHECKOUT", "Pair Rahul on tokenization to make the code freeze",
        "The payments cut-over currently lands after the peak code freeze. What if Rahul pairs "
        "with Priya on the tokenization API, refunds ship as full refunds only and the dual "
        "run is cut to one week, so the cut-over lands before the freeze?",
        "PAYMENTS", status="ready",
        added_tasks=(
            ScenarioAddedTask("Pair on tokenization edge cases", 3, "Rahul Verma",
                              after_task="Card tokenization API"),
        ),
        duration_overrides=(("Card tokenization API", 7), ("Refunds & partial captures", 3),
                            ("Dual-run reconciliation", 5)),
        allocations=(ScenarioAllocSpec("Rahul Verma", "PAYMENTS", 50, 0, 6),),
        target_weeks_delta=-2,
    ),
    ScenarioSpec(
        "DELIVERY", "Ship tracking first, dates on product pages later",
        "What if delivery dates on product pages move to next quarter and the team launches "
        "the tracking page for the top carriers first?",
        "TRACKING", status="draft",
        removed_tasks=("Show delivery date on product pages",),
        added_tasks=(
            ScenarioAddedTask("Tracking page for the top carriers", 3, "Marco Bellini",
                              after_task="Carrier tracking integrations"),
        ),
        milestone_pulls=(ScenarioMilestonePull("Tracking page live", -1),),
    ),
    ScenarioSpec(
        "PEAK", "Pre-scale for peak instead of tuning autoscaling",
        "What if we pre-scale to the traffic forecast for peak week instead of tuning "
        "autoscaling policies, and Sam's on-call week moves out of the run-up?",
        "PEAKSCALE", status="draft",
        removed_tasks=("Autoscaling policies",),
        added_tasks=(
            ScenarioAddedTask("Pre-scale for peak week", 2, "Sam Adeyemi",
                              after_task="Checkout waiting room"),
        ),
        availability=(
            ScenarioAvailSpec("Sam Adeyemi", 2, 3, 1.0, "On-call week moved after peak"),
        ),
        milestone_pulls=(ScenarioMilestonePull("5x load test passed", -1),),
        target_weeks_delta=-1,
    ),
    ScenarioSpec(
        "MARKETPLACE", "Plan around the seller team's holiday leave",
        "What if Kofi and Victor are both out in the run-up to the holidays? Model the dip and "
        "the buffer bulk upload needs to absorb it.",
        "SELLERS", status="draft",
        duration_overrides=(("Bulk listing upload", 16),),
        availability=(
            ScenarioAvailSpec("Kofi Boateng", 3, 5, 0.0, "Holiday leave"),
            ScenarioAvailSpec("Victor Lindgren", 4, 6, 0.3, "Reduced hours"),
        ),
        milestone_pulls=(ScenarioMilestonePull("100 sellers onboarded", 2),),
        target_weeks_delta=2,
    ),
    ScenarioSpec(
        "DISCOVERY", "Launch the home feed with a popular-items fallback",
        "What if the personalized home feed launches with a popular-items fallback for new "
        "shoppers, and Tobias spends more of his time on the recommendations API?",
        "RECS", status="draft",
        added_tasks=(
            ScenarioAddedTask("Popular-items fallback", 2, "Diego Ramos",
                              after_task="Recommendations API"),
        ),
        duration_overrides=(("Personalized home feed", 5),),
        allocations=(ScenarioAllocSpec("Tobias Klein", "RECS", 50, 0, 8),),
        milestone_pulls=(ScenarioMilestonePull("Home feed beta", -1),),
        target_weeks_delta=-1,
    ),
)


# Executive feedback left on specific views (USER_FLOWS §BR). Open ones roll up into the
# business review; the lead teams answer them where the work is.
LEADERSHIP_NOTES: tuple[LeadershipNoteSpec, ...] = (
    LeadershipNoteSpec(
        "CHECKOUT", "initiative", _email("elena"), "priority",
        "The payments cut-over landing after the code freeze is the biggest risk to peak. "
        "Please bring options this week, including keeping the current provider through peak.",
        priority=1, target_kind="risk",
        target_title="Payment provider migration slips past the peak code freeze",
        created_days_ago=2,
    ),
    LeadershipNoteSpec(
        "CHECKOUT", "initiative", _email("kwame"), "watch",
        "Watching the checkout GA date; the spring campaign plan builds on it.",
        target_kind="milestone", target_title="Checkout GA", created_days_ago=4,
    ),
    LeadershipNoteSpec(
        "DELIVERY", "initiative", _email("kwame"), "feedback",
        "I lean towards the conservative promise date: a date we keep beats a date that sells. "
        "Happy to look at the conversion numbers together.",
        target_kind="decision", target_title="Promise dates: conservative vs optimistic",
        created_days_ago=6, status="acknowledged",
        response="Thanks. The conversion analysis lands Thursday and we'll bring both options "
                 "to the review.",
        responder_email=_email("oliver"),
    ),
    LeadershipNoteSpec(
        "PEAK", "initiative", _email("elena"), "priority",
        "Zero checkout downtime is the one goal for peak this year. Anything that puts it at "
        "risk comes to me directly.",
        priority=1, target_kind="outcome", target_title="Zero checkout downtime during peak",
        created_days_ago=3,
    ),
    LeadershipNoteSpec(
        "DISCOVERY", "initiative", _email("kwame"), "feedback",
        "Halving zero-result searches is a great result; let's show it in the quarterly "
        "business review.",
        created_days_ago=9, status="resolved",
        response="Added to the review deck with the before and after numbers.",
        responder_email=_email("tobias"),
    ),
    LeadershipNoteSpec(
        "MARKETPLACE", "initiative", _email("kwame"), "priority",
        "Sellers keep asking about fees. Please settle the commission model before we onboard "
        "the next hundred sellers.",
        priority=2, target_kind="decision",
        target_title="Commission model: flat vs category-based", created_days_ago=2,
    ),
    LeadershipNoteSpec(
        "PAYOUTS", "project", _email("elena"), "watch",
        "Watching the first seller payout; finance wants a dry run before real money moves.",
        target_kind="milestone", target_title="First seller payout", created_days_ago=1,
    ),
    LeadershipNoteSpec(
        "TRACKING", "project", _email("claire"), "watch",
        "Keeping an eye on the carrier integrations. I can escalate with the two regional "
        "carriers if that helps.",
        created_days_ago=2,
    ),
)


def demo_connections(flagship_project_id: int) -> list[DemoConnection]:
    return [
        DemoConnection("jira", "Jira — jira.example.com", {
            "demo": True,
            "base_url": "https://jira.example.com",
            "jira_project_key": "SHOP",
            "email": _email("demo"),
            "board_id": 1,
            "story_point_field": "customfield_10016",
            "epic_issue_type": "Epic",
            "story_issue_type": "Story",
        }),
        DemoConnection("github", "GitHub — example-shop/checkout", {
            "demo": True, "owner": "example-shop", "repo": "checkout",
        }),
        DemoConnection("gdrive", "Google Drive — Shop docs", {
            "demo": True, "folder_id": "demo-folder",
        }),
        # The organization artifact sync (USER_FLOWS §V11) over the offline Compliance API mock.
        DemoConnection("claude", "Claude artifacts — shop.example.com", {"demo": True}),
    ]


# --------------------------------------------------------------------------- #
# Review queue — open change proposals a Claude session staged from the week's signal
# (USER_FLOWS §AA). The first reshapes a schedule (edits, a new phase, new dependencies,
# knock-on shifts past a hard deadline); the second only touches registers.
# --------------------------------------------------------------------------- #
_SLACK = "https://example.slack.com/archives"

PROPOSALS: tuple[ProposalSpec, ...] = (
    ProposalSpec(
        "PAYMENTS", "Payments: tokenization slip + pre-freeze PCI pentest",
        "From this week's #payments standups, the security sync and the provider thread: "
        "tokenization needs four more days for network-token edge cases, security wants an "
        "external pentest before any live traffic moves, and refunds can ship full-refund-only "
        "to claw some time back. Net effect: the cut-over moves out — worth a look before we "
        "commit to the freeze date.",
        _email("rahul"), "claude-session (architecture persona)",
        items=(
            ProposalItemSpec(
                "task", "update", {"duration": 16}, target="Card tokenization API",
                reason="Network-token edge cases need ~4 more days (Priya, Tuesday standup).",
                source_kind="slack", source_label="#payments — standup thread, Tuesday",
                source_url=f"{_SLACK}/C0PAYMENTS/p1718000000000100"),
            ProposalItemSpec(
                "task", "update", {"duration": 4}, target="Refunds & partial captures",
                reason="Ship full refunds only at cut-over; partial captures follow after peak.",
                source_kind="meeting", source_label="Payments weekly — scope trade-offs"),
            ProposalItemSpec(
                "task", "create", {"name": "PCI hardening", "type": "summary"}, ref="pci",
                reason="Security asked for a dedicated hardening phase before cut-over.",
                source_kind="meeting", source_label="Security sync — PCI readiness"),
            ProposalItemSpec(
                "task", "create",
                {"name": "External penetration test", "duration": 8, "parent_ref": "pci",
                 "assignee": "Isabel Moreno"},
                ref="pentest",
                reason="An external pentest is a precondition for moving live card traffic.",
                source_kind="meeting", source_label="Security sync — PCI readiness"),
            ProposalItemSpec(
                "task", "create",
                {"name": "Fix pentest findings", "duration": 4, "parent_ref": "pci",
                 "assignee": "Gabriel Silva"},
                ref="fixes",
                reason="Budget for remediation — the last pentest produced two high findings."),
            ProposalItemSpec(
                "dependency", "create",
                {"predecessor": "Payment webhooks & retries", "successor_ref": "pentest"},
                reason="The pentest needs the full payment flow in place."),
            ProposalItemSpec(
                "dependency", "create",
                {"predecessor_ref": "pentest", "successor_ref": "fixes"}),
            ProposalItemSpec(
                "dependency", "create",
                {"predecessor_ref": "fixes", "successor": "Cut over remaining traffic"},
                reason="No live traffic moves until the findings are fixed."),
            ProposalItemSpec(
                "milestone", "update", {"target_date_weeks": 6, "status": "at_risk"},
                target="Payments cut-over",
                reason="With the pentest in the path the cut-over can't land in four weeks."),
            ProposalItemSpec(
                "blocker", "create",
                {"task": "Dual-run reconciliation",
                 "reason": "Finance hasn't granted access to the settlement reports.",
                 "category": "external", "severity": "high", "owner": "Ethan Wu",
                 "needed_by_weeks": 2},
                reason="Ethan can't start the dual run without the settlement exports.",
                source_kind="email", source_label="Re: Settlement report access (Finance)"),
            ProposalItemSpec(
                "risk", "create",
                {"title": "Pentest vendor has no slot before the code freeze",
                 "category": "external", "probability": "medium", "impact": "high",
                 "owner": "Isabel Moreno",
                 "mitigation": "Hold a provisional slot now; fall back to the retainer vendor."},
                source_kind="email", source_label="Pentest SOW — vendor availability"),
            ProposalItemSpec(
                "doc_reference", "create",
                {"url": f"{_DRIVE}/doc-payments-pentest-sow/view", "kind": "other",
                 "title": "Pentest statement of work"},
                source_kind="drive", source_label="Pentest statement of work"),
        ),
    ),
    ProposalSpec(
        "TRACKING", "Tracking: carrier sync follow-ups",
        "Notes from Thursday's carrier sync. No schedule changes — these keep the risk "
        "register, the outcome and the launch milestone honest.",
        _email("amina"), "claude-session (engineering persona)",
        items=(
            ProposalItemSpec(
                "risk", "update",
                {"status": "mitigating",
                 "mitigation": "Two carriers moved to webhooks; the rest poll with backoff."},
                target="Carrier APIs rate-limit tracking polls",
                reason="Marco confirmed the webhook switch for the two largest carriers.",
                source_kind="meeting", source_label="Carrier sync — Thursday"),
            ProposalItemSpec(
                "outcome", "update", {"current_value": 90.5}, target="Promised date met",
                reason="Last week's delivered-on-time rate from the logistics dashboard.",
                source_kind="document", source_label="Logistics weekly report"),
            ProposalItemSpec(
                "milestone", "update", {"target_date_weeks": 3}, target="Tracking page live",
                reason="Launch waits for the two regional carriers' credentials.",
                source_kind="meeting", source_label="Carrier sync — Thursday"),
            ProposalItemSpec(
                "decision", "create",
                {"title": "Prefer carrier webhooks; poll only where none exist",
                 "context": "Polling every carrier hits rate limits at peak volume.",
                 "decision": "Subscribe to webhooks where a carrier offers them and keep "
                             "hourly polling as the fallback.",
                 "reversibility": "two_way"},
                reason="Agreed in the sync; needs an owner and a written record."),
            ProposalItemSpec(
                "feature", "create",
                {"title": "Proactive delay alerts",
                 "idea": "Shoppers find out a parcel is late when it does not arrive. Tell them "
                         "as soon as a carrier reports a delay, with the new date.",
                 "for_whom": "Shoppers waiting on a delivery.",
                 "why_now": "'Where is my order' contacts double in the weeks carriers slip.",
                 "size": "m", "owner": "Amina Diallo"},
                reason="Raised in the sync: an idea for the lifecycle board, not yet work.",
                source_kind="meeting", source_label="Carrier sync — Thursday"),
        ),
    ),
    # Where a component lives in code, as a session learned it from the reviews it ran: the
    # ledger's modules sit under the payments service's own binding (§16.10).
    ProposalSpec(
        "PAYMENTS", "Payments: where the ledger lives in the code",
        "The learning suite's reviews of the ledger work kept touching services/payments/ledger. "
        "Bind the payments-ledger component there, so its drift scan and its house rules find "
        "the right files.",
        _email("rahul"), "claude-session (learning suite)",
        items=(
            ProposalItemSpec(
                "code_binding", "create",
                {"component": "payments-ledger", "path_glob": "services/payments/ledger/**",
                 "repo": "example-shop/checkout", "module_prefix": "shop.payments.ledger"},
                reason="Every ledger review of the last month changed files under this path.",
                source_kind="github", source_label="example-shop/checkout — the ledger's PRs"),
        ),
    ),
)


# --------------------------------------------------------------------------- #
# Reviews that keep saying the same thing (docs/LEARNING_SUITE.md §16.10): the Payments
# rule suggestions find one theme for the code (it names the suite's security lens, so it
# becomes a proposal for one of the suite's knowledge packs, offered at a feature's learn step)
# and one for the process (a rule canopy keeps).
# --------------------------------------------------------------------------- #
_CONSTANT_TIME = ("pythonic.security: the {} signature is compared with == rather than in "
                  "constant time")
REVIEW_NOTES: tuple[ReviewNoteSpec, ...] = (
    ReviewNoteSpec("PAYMENTS", "Sandbox integration spike", _email("rahul"), 30, (
        (_CONSTANT_TIME.format("webhook"), "services/payments/provider/webhooks.py"),
        ("The hand-off names no rollback plan for the release.", None),
    )),
    ReviewNoteSpec("PAYMENTS", "Provider contract & onboarding", _email("ingrid"), 44, (
        (_CONSTANT_TIME.format("callback"), "services/payments/provider/callbacks.py"),
        ("No rollback plan in the hand-off before the release goes out.", None),
    )),
    ReviewNoteSpec("PAYMENTS", "Provider evaluation", _email("rahul"), 58, (
        (_CONSTANT_TIME.format("sandbox"), "services/payments/provider/sandbox.py"),
    )),
    ReviewNoteSpec("PAYMENTS", "Payments architecture & PCI scope", _email("ingrid"), 50, (
        ("The hand-off has no rollback plan for this release.", None),
    )),
)


# --------------------------------------------------------------------------- #
# Rules — working agreements and the Definition of Done (docs/AGENT_EXECUTION.md §10)
# --------------------------------------------------------------------------- #
RULES: tuple[RuleSpec, ...] = (
    RuleSpec("workspace", "small-prs", "Keep pull requests small",
             "Aim for under 400 changed lines. Split larger work into slices that ship behind "
             "a flag rather than one long-lived branch."),
    RuleSpec("workspace", "tests-added", "Tests added at the right level",
             "New behaviour has tests where it lives: unit tests for logic, an integration test "
             "for anything crossing a service boundary.",
             kind="attestation", enforcement="warn", roles=("implementer",), locked=True),
    RuleSpec("workspace", "escalation", "Who to ask when stuck",
             "Ask the task's assignee first, then the project's owner. Don't guess at "
             "product behaviour — ask_human with the options you see."),
    RuleSpec("team:SHOP", "flags", "Feature-flag shopper-visible changes",
             "Anything a shopper can see ships dark behind a flag and is turned on per "
             "market.", kind="attestation", enforcement="warn", roles=("implementer",)),
    RuleSpec("team:OPS", "runbook", "Runbook updated for operational changes",
             "A change to alerting, retries, queues or scaling updates the service's runbook "
             "in the same PR.", kind="attestation", enforcement="warn"),
    RuleSpec("project:PAYMENTS", "small-prs", "Payments PRs stay under 200 lines",
             "Payment code is reviewed line by line; keep each PR under 200 changed lines."),
    RuleSpec("project:PAYMENTS", "card-data", "Card data stays in the provider's vault",
             "Never log, store or forward a card number or CVC. Services see tokens only; "
             "scan new log lines for anything card-shaped.",
             kind="attestation", enforcement="block", paths=("services/payments/**",),
             source_adr="Tokenize cards through the provider vault"),
    RuleSpec("project:SEARCH", "escalation", "Who to ask when stuck", disabled=True),
)


WEBHOOKS: tuple[WebhookSpec, ...] = (
    WebhookSpec("team:SHOP", "Shopping Experience decisions", "https://hooks.slack.example.com/"
                "services/T000/B000/demo", ("gate.opened", "gate.escalated"), format="slack"),
    WebhookSpec("project:PAYMENTS", "Payments runner", "https://runner.shop.example.com/canopy",
                ("work.ready", "gate.decided")),
)


# The learning suite (docs/LEARNING_SUITE.md): an admin connected it, and a session's handshake
# brought the suite's vocabulary — the kits and lenses, concerns, dimensions and sources a
# development profile names — and the link to its knowledge home, sent as `rulebook`: its
# review store's knowledge sheet (from suite 0.34.2; 0.34.1 sent its frozen rulebook catalog's).
# Payments is in PCI scope, so its profile has a floor (medium, and security always runs); the
# tokenization API goes heavier still.
LEARNING_SUITE = LearningSuiteSpec(
    enabled_by_email=_email("admin"),
    suite_name="deep-context",  # its hub's name: a brief names the hub's commands by it
    suite_version="0.54.0",
    vocabulary={
        "levels": ["light", "medium", "heavy"],
        "stages": ["idea", "requirements", "design", "plan", "build", "review", "verify",
                   "release", "learn"],
        "kits": {
            "pythonic": {"lenses": ["correctness", "security", "performance", "testing"]},
            "design": {"lenses": ["boundaries", "reliability", "security"]},
            "frontend": {"lenses": ["accessibility", "performance", "security"]},
            "ux": {"lenses": ["accessibility", "copy", "flows"]},
        },
        "concerns": ["security", "privacy", "accessibility", "performance", "reliability",
                     "testing"],
        "dimensions": ["behaviour", "data", "security", "performance", "reliability",
                       "compatibility"],
        "sources": ["slack", "jira", "gdrive", "web", "history"],
    },
    rulebook_url=f"{KNOWLEDGE_SHEET}/edit",
    handshake_by_email=_email("rahul"),
    session_ref="demo-session-7f3a",
    profiles=(
        ProfileSpec("PAYMENTS", {
            "effort": "medium", "kits": ["pythonic", "design"], "lead": "pythonic",
            "stages": {"review": "heavy", "verify": "heavy"},
            "minimum": "medium", "required": ["security"], "verify_on": ["staging"],
            "note": "Card data is in PCI scope: never below medium, and security always runs. "
                    "Verify runs against staging, where the card network's sandbox answers.",
        }),
        ProfileSpec("PAYMENTS", {
            "effort": "heavy", "verify_on": ["anywhere"],
            "note": "The vault's own API: every path in it is in PCI scope.",
        }, task="Card tokenization API"),
        ProfileSpec("ONEPAGE", {
            "kits": ["frontend", "ux", "pythonic"], "lead": "frontend",
            "skip": ["source:slack"],
            "note": "The checkout page leads; decisions are read from the tickets, not Slack.",
        }),
        ProfileSpec("ONEPAGE", {
            "effort": "light",
            "note": "An experiment behind a flag, removed after the test.",
        }, task="A/B test vs legacy checkout"),
    ),
)


# The knowledge index (docs/LEARNING_SUITE.md §7): what the learning suite's review store knows,
# pushed by the architect's sessions once the store changed (after a curate, a research or a
# feature's learn step) — titles and links, never the text. The suite pushes one scope of its
# store at a time, each the scope's whole list at a digest of it: the checkout repository's own
# packs (`checkout.<component>`), and the organisation's library packs (`house`) as the
# workspace's Global. A reference is the suite's id: an item's (`<pack>.<item>`),
# `component:<pack id>` for a profile, `lesson:<item id>`; a link is the entry's row in the
# suite's knowledge sheet (Packs is tab 0, Items tab 1, Settings tab 4). The suite pushes with no
# home document, so its entries are personal to the pusher; here the team has registered the
# knowledge sheet as a design document of kind `knowledge` and pushes from it, so everyone sees
# them. The library's next list came in parts at a new version and its last part is still to come,
# so the rule no part has listed yet shows as stale. The repository's second push was complete and
# left out the fraud-screening pack the store had retired, which retired its profile. Every house
# rule and decision check carries the suite's two counts (suite 0.34.2, from a team-wide read of
# its review log): the reviews that cited it and the review store's waivers of it, so the
# Knowledge tab lists a rule no review has cited yet and one often waived; a decision check names
# its ADR by key (`adr`, ADR-<nnnn>). Priya's own session pushed from her own store, with no home
# document: her lesson is seen by her alone. Leo's session pushed from his own store too, and
# he shared that index on the project, so everyone sees his lesson as shared by him.
_PRIYA_SHEET = "https://docs.google.com/spreadsheets/d/1ExamplePriyaKnowledgeSheetDemo00000"
_PACKS, _ITEMS, _SETTINGS = 0, 1, 4  # the knowledge sheet's tabs


def _row(tab: int, row: int, sheet: str = KNOWLEDGE_SHEET) -> str:
    """An entry's link: its row in a knowledge sheet (fictional ids, they open nothing)."""
    return f"{sheet}/edit#gid={tab}&range=A{row}"


_RULE_MONEY = KnowledgeEntrySpec(
    "house.money-minor-units", "house_rule",
    "Money is an integer number of minor units, never a float", "must-fix",
    home_url=_row(_ITEMS, 2), counts=(("citations", 14), ("waivers", 0)))
_RULE_TIMEOUTS = KnowledgeEntrySpec(
    "house.provider-timeouts", "house_rule",
    "Every call to a provider has a timeout and a bounded retry", "should-fix",
    home_url=_row(_ITEMS, 3), counts=(("citations", 6), ("waivers", 4)))  # often waived
# Proposed: an item still to verify in the suite's review store.
_RULE_REFUNDS = KnowledgeEntrySpec(
    "house.refunds-through-ledger", "house_rule",
    "Refunds go through the ledger, never straight to the provider", "should-fix", "proposed",
    home_url=_row(_ITEMS, 5), counts=(("citations", 0), ("waivers", 0)))  # never cited yet
_CHECKOUT_PACKS = (
    KnowledgeEntrySpec("component:checkout.payments-ledger", "component_profile",
                       "payments-ledger: what the suite knows of it",
                       home_url=_row(_PACKS, 3), components=("payments-ledger",),
                       counts=(("facts", 11), ("lessons", 0))),
    KnowledgeEntrySpec("component:checkout.payments-service", "component_profile",
                       "payments-service: what the suite knows of it",
                       home_url=_row(_PACKS, 2), components=("payments-service",),
                       counts=(("facts", 22), ("lessons", 1))),
    # A decision check is an item of kind decision: its own id, and the ADR it checks.
    KnowledgeEntrySpec("checkout.payments-service.vault-only", "decision_check",
                       "Card numbers reach the provider vault and nothing else", "must-fix",
                       home_url=_row(_ITEMS, 8),
                       adr="Tokenize cards through the provider vault",
                       components=("payments-service",),
                       counts=(("citations", 3), ("waivers", 0))),
    KnowledgeEntrySpec("checkout.payments-service.webhook-idempotency", "house_rule",
                       "Webhook handlers are idempotent on the provider's event id", "must-fix",
                       home_url=_row(_ITEMS, 9), components=("payments-service",),
                       counts=(("citations", 5), ("waivers", 1))),
    KnowledgeEntrySpec("lesson:checkout.payments-service.idempotency-key-ttl", "lesson",
                       "An idempotency key has to outlive the provider's timeout",
                       home_url=_row(_ITEMS, 10), components=("payments-service",)),
    # canopy takes a run recipe, though the suite sends none yet (its runs stay in Settings).
    KnowledgeEntrySpec("run:example-shop/checkout", "run_recipe",
                       "workstation (compose), or anywhere (processes)",
                       home_url=_row(_SETTINGS, 6),
                       targets=({"name": "compose", "kind": "compose",
                                 "on": "machine:workstation", "service": "services/checkout"},
                                {"name": "processes", "kind": "processes", "on": "anywhere"})),
)
_LEO_SHEET = "https://docs.google.com/spreadsheets/d/1ExampleLeoKnowledgeSheetDemo000000000"
_KNOWLEDGE_HOME = "Deep context — knowledge"
KNOWLEDGE: tuple[KnowledgePushSpec, ...] = (
    KnowledgePushSpec("PAYMENTS", _email("rahul"), (
        _RULE_MONEY, _RULE_TIMEOUTS,
        KnowledgeEntrySpec("house.log-identifiers", "house_rule",
                           "Log identifiers, never card or personal data", "must-fix",
                           home_url=_row(_ITEMS, 4), counts=(("citations", 9), ("waivers", 1))),
        _RULE_REFUNDS,
    ), scope_level="workspace", scope_label="Global", source_version="9d41c07ab2e5",
        complete=True, home_doc=_KNOWLEDGE_HOME),
    # The first part of the library's next list: the last part, marked complete, is to come.
    KnowledgePushSpec("PAYMENTS", _email("rahul"), (_RULE_MONEY, _RULE_TIMEOUTS, _RULE_REFUNDS),
                      scope_level="workspace", scope_label="Global",
                      source_version="e27b90f3c614", home_doc=_KNOWLEDGE_HOME),
    KnowledgePushSpec("PAYMENTS", _email("rahul"), (
        KnowledgeEntrySpec("component:checkout.fraud-screening", "component_profile",
                           "fraud-screening: what the suite knows of it",
                           home_url=_row(_PACKS, 4), components=("fraud-screening",),
                           counts=(("facts", 2), ("lessons", 0))),
        *_CHECKOUT_PACKS,
    ), scope_label="example-shop/checkout", source_version="b5c8e1d2a907", complete=True,
        home_doc=_KNOWLEDGE_HOME),
    KnowledgePushSpec("PAYMENTS", _email("rahul"), _CHECKOUT_PACKS,
                      scope_label="example-shop/checkout", source_version="c3a9f04e6d18",
                      complete=True, home_doc=_KNOWLEDGE_HOME),
    KnowledgePushSpec("PAYMENTS", _email("priya"), (
        KnowledgeEntrySpec("lesson:checkout.payment-provider.sandbox-off-peak", "lesson",
                           "The provider's sandbox rate-limits: run its suite off-peak",
                           home_url=_row(_ITEMS, 2, _PRIYA_SHEET),
                           components=("payment-provider",)),
    ), scope_label="example-shop/checkout", source_version="5f0e3b71c2d4", complete=True),
    # Leo reviewed the 3-D Secure task and has a part in the project, so he could share.
    KnowledgePushSpec("PAYMENTS", _email("leo"), (
        KnowledgeEntrySpec("lesson:checkout.payment-provider.threeds-blocked-frame", "lesson",
                           "A blocked 3-D Secure frame has to fall back to a redirect",
                           home_url=_row(_ITEMS, 2, _LEO_SHEET),
                           components=("payment-provider",)),
    ), scope_label="example-shop/checkout", source_version="a1c7e90d44b2", complete=True,
        share=True),
)


# The feature lifecycle (docs/LEARNING_SUITE.md §4): features at most stages of the board, made
# and moved through the lifecycle service by the people who did it — the exit checks assessed,
# each waiver and "go on" recorded, canopy following the stories — then dated back. Two alerts
# come of it: the wallet idea has waited on a person past the SLA, and the orchestration idea
# has sat in its stage far longer than the team's ideas usually do.
FEATURES: tuple[FeatureSpec, ...] = (
    # The flagship, building: product framed it, the tech lead took it through design, and
    # canopy moved it to build when its first story started.
    FeatureSpec(
        "ONEPAGE", "One-page checkout",
        "Shoppers abandon a five-step checkout. Let them review the cart, give an address, "
        "choose delivery and pay on a single page.",
        _email("sarah"), 70, "build",
        for_whom="Every shopper, guests and signed-in alike.",
        why_now="Forced steps are the largest drop-off in the funnel analysis, and the new "
                "page has to land before peak.",
        size="xl", owner="Rahul Verma", outcome="Faster checkout",
        specs=("One-page checkout",),
        decisions=("Server-side checkout session as the source of truth",),
        docs=("One-page checkout PRD",),
        moves=(
            FeatureMoveSpec("requirements", 64, "The funnel analysis is in: writing the PRD."),
            FeatureMoveSpec("design", 52, "Product signed the PRD off at the kickoff.",
                            go_on=True),
            FeatureMoveSpec("plan", 41, "Design approved, with the session decision accepted.",
                            by=_email("rahul"), followed_days_ago=(36,)),
        ),
    ),
    # Waiting on a person: its requirements have been in review for five days, past the
    # project's 72-hour decision SLA.
    FeatureSpec(
        "ONEPAGE", "Express wallet checkout",
        "Returning shoppers on phones type a card number on a small screen. Let them pay with "
        "the wallet on their device in one tap.",
        _email("sarah"), 21, "requirements",
        for_whom="Shoppers on phones, most of them returning.",
        why_now="Mobile checkout converts at half the desktop rate.",
        size="m", owner="Leo Martins", outcome="Lift checkout conversion",
        docs=("Wallet checkout: requirements",),
        moves=(FeatureMoveSpec("requirements", 13,
                               "Which wallets ship at GA is the open question."),),
    ),
    # Planned with its design stage skipped: each skipped check waived with a reason, the
    # approvals answered with "go on". Its plan is still a draft.
    FeatureSpec(
        "ONEPAGE", "Checkout fast-follows",
        "The small requests that piled up in the beta: saved addresses, gift messages, and "
        "editing an order just after placing it.",
        _email("sarah"), 30, "plan",
        for_whom="Returning shoppers and gift buyers.",
        why_now="Support tickets from the beta name these three most often.",
        size="s", owner="Rahul Verma", outcome="Halve checkout abandonment",
        # Its spec's stories wait for the tasks the plan makes once a person finalises it.
        specs=("Checkout fast-follows",),
        plans=("Checkout fast-follows",),
        moves=(
            FeatureMoveSpec("requirements", 26),
            FeatureMoveSpec(
                "plan", 9, "Small changes inside the one-page design: no design stage.",
                go_on=True, by=_email("rahul"),
                waivers=(("design_registered", "They build on the one-page checkout design."),
                         ("components_known", "Only web-checkout and checkout-api change."))),
        ),
    ),
    # Paused as an idea: it waits for tokenized payments, as its decision does.
    FeatureSpec(
        "ONEPAGE", "Saved cards for returning shoppers",
        "Returning shoppers enter their card on every order. Offer to keep a token of it for "
        "next time.",
        _email("sarah"), 47, "idea", "paused",
        for_whom="Signed-in shoppers who order more than once a quarter.",
        size="m", owner="Sarah Chen", outcome="Lift checkout conversion",
        decisions=("Save cards for returning shoppers",),
        moves=(FeatureMoveSpec("pause", 33, "Waits for tokenized payments to go live."),),
    ),
    # In verify, waiting on QA's sign-off: Payments runs verify at heavy (PCI scope), so the
    # approval must be given. canopy carried it from plan to verify as its story finished.
    FeatureSpec(
        "PAYMENTS", "Separate payments ledger",
        "Keep payment records in a ledger of their own, written once per idempotency key, "
        "instead of in the orders database.",
        _email("priya"), 50, "verify",
        for_whom="Finance, who reconcile settlements, and every service that reads orders.",
        why_now="The cut-over needs a ledger that reconciles with the new provider.",
        size="l", owner="Priya Shah", no_outcome=True,
        specs=("Separate payments ledger",),
        decisions=("Store payment data in the shared orders database",),
        docs=("Payments reference architecture", "Payments ledger: validation report"),
        moves=(
            FeatureMoveSpec("requirements", 45),
            FeatureMoveSpec("design", 38, "The PCI scope review stands in for a PRD.",
                            go_on=True),
            FeatureMoveSpec("plan", 31, "Reviewed with the architect at the design sync.",
                            go_on=True, followed_days_ago=(29, 23.1, 23)),
        ),
    ),
    # Being built through the agent work queue while the learning suite is connected: its
    # 3-D Secure story was planned, built, reviewed and QA'd by sessions, each artifact citing
    # the vault decision, and waits on a person's sign-off. Its trace shows each task with its
    # pull request, review and QA report (docs/LEARNING_SUITE.md §8).
    FeatureSpec(
        "PAYMENTS", "Tokenized card payments",
        "Card numbers pass through our services today. Tokenize them in the browser with the "
        "provider's vault, so our systems only ever see tokens.",
        _email("priya"), 75, "build",
        for_whom="Every card-paying shopper, and the payments team (PCI scope).",
        why_now="The provider migration needs it, and the one-page checkout builds on it.",
        size="l", owner="Priya Shah", outcome="Lower payment processing cost",
        specs=("Tokenized card payments",),
        decisions=("Tokenize cards through the provider vault",),
        docs=("Tokenization API design",),
        moves=(
            # PCI scope made its requirements and design the longest the team has had.
            FeatureMoveSpec("requirements", 72),
            FeatureMoveSpec("design", 52, "The migration brief stands in for a PRD.",
                            go_on=True),
            FeatureMoveSpec("plan", 31, "The vault decision and the API design were reviewed "
                            "together.", go_on=True, followed_days_ago=(26,)),
        ),
    ),
    # Stalled: an idea for five weeks, where the team's ideas usually move on within a week.
    FeatureSpec(
        "PAYMENTS", "Payment orchestration layer",
        "One provider is a single point of failure at peak. Route payments through a thin "
        "layer that can fail over to a second provider and route by cost.",
        _email("priya"), 36, "idea",
        for_whom="Shoppers at peak, and finance (processing cost).",
        why_now="The sandbox outage showed what a provider outage would cost at peak.",
        size="xl", owner="Gabriel Silva", outcome="Lower payment processing cost",
        decisions=("Single provider vs payment orchestration layer",),
        source_kind="slack", source_label="#payments, the sandbox outage thread",
    ),
    # Abandoned in requirements, with the reason: the provider's vault won.
    FeatureSpec(
        "PAYMENTS", "Run our own card vault",
        "Keep card tokens in a vault we run, so we are not tied to one provider.",
        _email("priya"), 58, "requirements", "abandoned",
        for_whom="The payments team, for portability between providers.",
        size="l", owner="Gabriel Silva", outcome="Lower payment processing cost",
        # Raised by an engineer, moved by a planner: only its owner or a planner moves it.
        moves=(
            FeatureMoveSpec("requirements", 55, by=_email("rahul")),
            FeatureMoveSpec("abandon", 49, "The provider's vault keeps our services out of PCI "
                            "scope; running our own is not worth it.", by=_email("rahul")),
        ),
    ),
    # The whole lifecycle, closed: the outcome was validated and the feature record kept.
    FeatureSpec(
        "SEARCH", "Typo-tolerant search",
        "Shoppers who misspell a product name get zero results and leave.",
        _email("tobias"), 80, "learn", "closed",
        for_whom="Every shopper who searches, most of them on phones.",
        why_now="Zero-result searches were 8% of all searches.",
        size="m", owner="Tobias Klein", outcome="Fewer zero-result searches",
        specs=("Typo-tolerant search",),
        docs=("Search indexing design", "Relevance test set", "Typo tolerance: release notes",
              "Typo tolerance: feature record"),
        moves=(
            FeatureMoveSpec("requirements", 76),
            FeatureMoveSpec("design", 71, "Agreed at the relevance review.", go_on=True),
            FeatureMoveSpec("plan", 64, "The indexing design covers it.", go_on=True,
                            followed_days_ago=(40, 30, 29)),
            FeatureMoveSpec("release", 22, "Signed off at the relevance review.", go_on=True),
            FeatureMoveSpec("learn", 15),
            FeatureMoveSpec("close", 8, "Validated: zero-result searches at 3.1%."),
        ),
    ),
    # In design after a step back: reopened to requirements once, for merchandisers' pins.
    FeatureSpec(
        "SEARCH", "Learning-to-rank results",
        "Hand-tuned boosts have plateaued. Rank results with a model trained on what shoppers "
        "click and buy.",
        _email("nina"), 34, "design",
        for_whom="Shoppers with broad queries, where the order of results decides the click.",
        why_now="Offline NDCG is up 9% on the relevance test set.",
        size="l", owner="Nina Kowalski", outcome="Raise search conversion",
        decisions=("Ranking: learning-to-rank vs hand-tuned boosts",),
        moves=(
            FeatureMoveSpec("requirements", 30),
            FeatureMoveSpec("design", 25, go_on=True),
            FeatureMoveSpec("requirements", 22, "Merchandisers must still pin products for "
                            "campaigns: back to the requirements."),
            FeatureMoveSpec("design", 19, "Pinning stays, as a rule applied after ranking.",
                            go_on=True),
        ),
    ),
)


ECOMMERCE = Dataset(
    key="ecommerce",
    name="Online retail — e-commerce",
    description="A fictional online retailer: checkout, search, delivery, a marketplace and "
                "holiday-peak readiness (5 initiatives, 10 projects, 2 teams).",
    users=USERS, team_roles=TEAM_ROLES, engineers=ENGINEERS, availability=AVAILABILITY,
    allocations=ALLOCATIONS, initiatives=INITIATIVES, projects=PROJECTS,
    cross_project_handoffs=CROSS_PROJECT_HANDOFFS, scenarios=SCENARIOS,
    flagship_key="ONEPAGE", baseline_inflight_task="Integrate tokenized payments",
    github_repo="example-shop/checkout", jira_project_key="SHOP",
    # The epic the offline Jira mock serves (app/connectors/demo.py), so Resync works.
    jira_epic=("930200", "SHOP-200"),
    jira_task_keys=(("930101", "SHOP-101", "Checkout funnel analysis"),
                    ("930102", "SHOP-102", "One-page checkout UX"),
                    ("930103", "SHOP-103", "Checkout session service"),
                    ("930104", "SHOP-104", "Address & delivery step"),
                    ("930105", "SHOP-105", "Integrate tokenized payments"),
                    ("930106", "SHOP-106", "Guest checkout")),
    pull_requests=(
        PullRequestSpec(412, "Integrate tokenized card payments", "open", "priyashah",
                        "Integrate tokenized payments"),
        PullRequestSpec(415, "Handle 3-D Secure challenges in checkout", "open",
                        "gabrielsilva", "Integrate tokenized payments"),
        PullRequestSpec(398, "Checkout session service", "closed", "rahulverma",
                        "Checkout session service", merged=True),
    ),
    connections=demo_connections,
    leadership_notes=LEADERSHIP_NOTES,
    teams=TEAMS,
    proposals=PROPOSALS,
    agent_owner_email=_email("rahul"),
    rules=RULES,
    webhooks=WEBHOOKS,
    learning_suite=LEARNING_SUITE,
    knowledge=KNOWLEDGE,
    review_notes=REVIEW_NOTES,
    features=FEATURES,
)
