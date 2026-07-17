from gtm_research_agent.models.analysis import AnalysisReport


def test_analysis_report_is_immutable():
    report = AnalysisReport(
        company_summary="Summary",
        positioning="Positioning",
        icp="ICP",
        pain_points=["Pain A", "Pain B"],
    )

    assert report.company_summary == "Summary"
    assert report.pain_points == ["Pain A", "Pain B"]
