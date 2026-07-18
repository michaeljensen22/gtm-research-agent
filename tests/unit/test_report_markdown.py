from gtm_research_agent.models.analysis import (
    AnalysisReport,
    EvidenceCitation,
    QualificationAssessment,
    TargetPersona,
)
from gtm_research_agent.services.analysis.report_markdown import format_report_markdown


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
        page_count=3,
    )

    assert "# GTM research brief" in md
    assert "**Account:** https://acme.example/" in md
    assert "**Fit: STRONG**" in md
    assert "Ada Lovelace" in md
    assert "Lead with migration capacity" in md
    assert "https://jobs.ashbyhq.com/acme" in md
    assert "Company snapshot" in md
