from gtm_research_agent.models.icp import ICPProfile


def format_icp_block(profile: ICPProfile | None) -> str:
    """Render an ICP profile as a compact text block for prompt injection.

    Returns an empty string when no profile is supplied so the same templates
    work for generalized research.
    """
    if profile is None:
        return ""

    lines = [
        f"Name: {profile.name}",
        f"Offering: {profile.offering}",
    ]
    if profile.target_industries:
        lines.append(f"Target industries: {', '.join(profile.target_industries)}")
    if profile.target_company_size:
        lines.append(f"Target company size: {profile.target_company_size}")
    if profile.target_personas:
        lines.append(f"Target personas: {', '.join(profile.target_personas)}")
    if profile.pain_points_solved:
        lines.append(f"Pain points the seller solves: {', '.join(profile.pain_points_solved)}")
    if profile.disqualifiers:
        lines.append(f"Disqualifiers (not a fit if present): {', '.join(profile.disqualifiers)}")

    return "\n".join(lines)
