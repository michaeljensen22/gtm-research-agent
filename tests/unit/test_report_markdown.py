from gtm_research_agent.models.analysis import (
    AnalysisReport,
    EvidenceCitation,
    QualificationAssessment,
    TargetPersona,
)
from gtm_research_agent.models.prospecting import ProspectPerson, ProspectingReport
from gtm_research_agent.services.analysis.report_markdown import (
    build_deliverable_title,
    company_name_from_seed_url,
    format_prospecting_markdown,
    format_report_markdown,
    prospect_display_name,
)


def test_format_report_markdown_includes_qualification_and_people():
    report = AnalysisReport(
        company_summary="Acme builds widgets.",
        positioning="Enterprise widgets.",
        icp="Mid-market ops teams.",
        pain_points=["Manual reporting"],
        evidence=[
            EvidenceCitation(
                url="https://acme.example/about",
                snippet="We automate reporting",
                claim="Product focus",
            )
        ],
        qualification=QualificationAssessment(
            fit_rating="strong",
            fit_rationale="Clear eng org and backlog pressure.",
            matched_pain_points=["Engineering backlog"],
            outreach_angles=["Lead with migration capacity"],
            evidence=[
                EvidenceCitation(
                    url="https://jobs.ashbyhq.com/acme",
                    snippet="Senior Backend Engineer",
                    claim="Hiring backend eng",
                )
            ],
            target_personas=[
                TargetPersona(
                    name="Ada Lovelace",
                    title="VP Engineering",
                    linkedin_url="https://linkedin.com/in/ada",
                    rationale="Owns platform roadmap",
                )
            ],
        ),
    )

    md = format_report_markdown(
        report,
        seed_url="https://acme.example/",
        model="muse-spark-1.1",
    )

    assert "# GTM research brief" in md
    assert "**Account:** https://acme.example/" in md
    assert "**Model:** muse-spark-1.1" in md
    assert "**ICP:**" not in md
    assert "Pages read" not in md
    assert "**Fit: STRONG**" in md
    assert "Ada Lovelace" in md
    assert "Lead with migration capacity" in md
    assert "https://jobs.ashbyhq.com/acme" in md
    assert "Company snapshot" in md


def test_format_report_markdown_includes_icp_when_provided():
    report = AnalysisReport(
        company_summary="Linear builds issue tracking.",
        positioning="Modern project management.",
        icp="Software teams.",
        pain_points=["Tool sprawl"],
    )

    md = format_report_markdown(
        report,
        seed_url="https://linear.app/",
        model="muse-spark-1.1",
        icp_name="Cognition (Devin) — AI software engineers",
    )

    assert "**ICP:** Cognition (Devin) — AI software engineers" in md


def test_format_report_markdown_omits_blank_icp_name():
    report = AnalysisReport(
        company_summary="Acme builds widgets.",
        positioning="Enterprise widgets.",
        icp="Mid-market ops teams.",
        pain_points=["Manual reporting"],
    )

    md = format_report_markdown(report, icp_name="   ")

    assert "**ICP:**" not in md


def test_company_name_from_seed_url_strips_www_and_title_cases():
    assert company_name_from_seed_url("https://www.linear.app/") == "Linear"
    assert company_name_from_seed_url("https://linear.app/about") == "Linear"
    assert company_name_from_seed_url("https://acme.example/") == "Acme"
    assert company_name_from_seed_url(None) is None
    assert company_name_from_seed_url("") is None


def test_company_name_from_seed_url_humanizes_mashed_corporate_label():
    assert (
        company_name_from_seed_url("https://www.thewaltdisneycompany.com/")
        == "The Walt Disney Company"
    )


def test_prospect_display_name_prefers_summary_over_hostname():
    assert (
        prospect_display_name(
            company_summary="Linear builds issue tracking for modern software teams.",
            seed_url="https://www.linear.app/",
        )
        == "Linear"
    )
    assert (
        prospect_display_name(
            company_summary="not a usable summary without a capital lead",
            seed_url="https://www.linear.app/",
        )
        == "Linear"
    )


def test_prospect_display_name_extracts_name_before_exchange_parenthetical():
    summary = (
        "The Walt Disney Company (NYSE: DIS) is a diversified worldwide "
        "entertainment conglomerate headquartered in Burbank, CA."
    )
    assert (
        prospect_display_name(
            company_summary=summary,
            seed_url="https://www.thewaltdisneycompany.com/",
        )
        == "The Walt Disney Company"
    )


def test_prospect_display_name_uses_explicit_name_when_summary_unusable():
    assert (
        prospect_display_name(
            company_name="The Walt Disney Company",
            company_summary="not a usable summary without a capital lead",
            seed_url="https://www.thewaltdisneycompany.com/",
        )
        == "The Walt Disney Company"
    )


def test_build_deliverable_title_disney_from_company_summary():
    summary = (
        "The Walt Disney Company (NYSE: DIS) is a diversified worldwide "
        "entertainment conglomerate headquartered in Burbank, CA."
    )
    assert (
        build_deliverable_title(
            icp_name="Cursor — AI code editor",
            company_summary=summary,
            seed_url="https://thewaltdisneycompany.com/",
        )
        == "Cursor <> The Walt Disney Company"
    )


def test_build_deliverable_title_with_icp_and_prospect():
    assert (
        build_deliverable_title(
            icp_name="Cognition (Devin) — AI software engineers",
            seed_url="https://www.linear.app/",
        )
        == "Cognition (Devin) <> Linear"
    )
    assert (
        build_deliverable_title(
            icp_name="Cognition (Devin) - AI software engineers",
            seed_url="https://www.linear.app/",
        )
        == "Cognition (Devin) <> Linear"
    )
    assert (
        build_deliverable_title(
            icp_name="Cognition (Devin)",
            company_summary="Linear is the issue tracker built for speed.",
            seed_url="https://www.linear.app/",
        )
        == "Cognition (Devin) <> Linear"
    )


def test_build_deliverable_title_without_icp_uses_gtm_research_fallback():
    assert (
        build_deliverable_title(seed_url="https://acme.example/")
        == "GTM research <> Acme"
    )
    assert (
        build_deliverable_title(fallback="analysis-123")
        == "GTM research <> analysis-123"
    )


def test_format_prospecting_markdown_includes_sections():
    report = ProspectingReport(
        fit_rating="moderate",
        fit_rationale="Some engineering signal.",
        company_summary="Acme builds widgets.",
        people=[
            ProspectPerson(
                name="Ada Lovelace",
                title="VP Engineering",
                linkedin_url="https://linkedin.com/in/ada",
                email="ada@acme.example",
            )
        ],
        evidence=[
            EvidenceCitation(
                url="https://acme.example/about",
                snippet="We build tools for engineers",
                claim="Product focus",
            )
        ],
    )
    md = format_prospecting_markdown(
        report,
        seed_url="https://acme.example/",
        model="muse-spark-1.1",
        icp_name="Dev tools ICP",
    )
    assert "# Prospecting brief" in md
    assert "**ICP:** Dev tools ICP" in md
    assert "## Light fit" in md
    assert "## People to reach" in md
    assert "Ada Lovelace" in md
    assert "## Evidence" in md
