"""Controlled vocabulary for deterministic skill/certification extraction from
the real resume library (Phase 7d). Terms below were pulled directly from the
real `SKILLS`/`CERTIFICATIONS` sections across all 30 `agent/data/resumes/*.docx`
files (see the research pass that produced this list) — this is not an
invented taxonomy, it's the closed set of values that actually occur.

`INDUSTRIES` is deliberately empty: the resume library has no industry/sector
field anywhere in its real text (no "INDUSTRIES" section, no client/vertical
references) — populating it would mean inventing signal that isn't there.
`experts.industries` stays an empty array for every real resume until the
source data actually carries an industry signal; `query_experts_sql` treats
an empty vocabulary as "this dimension never contributes a match," not as
an error.
"""

SKILLS = {
    "AMPscript", "AWS", "Adobe Campaign", "Adobe Journey Optimizer", "Angular",
    "Ansible", "Articulate 360", "Azure", "Bash", "BigQuery", "CSS",
    "CloudFormation", "Cypress", "DNS", "Data Analysis", "Data360", "Databricks",
    "Docker", "Express", "Figma", "Gin", "Git", "GitHub Actions", "GitLab CI",
    "Go", "Google Cloud", "HTML", "Helm", "IAM", "Java", "JavaScript", "Jenkins",
    "Jest", "Journey Builder", "KMS", "Kafka", "Kubernetes", "Looker Studio",
    "MongoDB", "MySQL", "Next.js", "Node.js", "Pardot", "PostgreSQL", "Power BI",
    "Python", "React", "React Testing Library", "Redis", "Redux", "SMS",
    "SMS and push messaging", "SQL", "Salesforce Marketing Cloud", "Snowflake",
    "Spring Boot", "Tableau", "Terraform", "TypeScript", "VPC design", "VPN",
    "Webpack", "basic machine learning", "campaign reporting", "email QA",
    "load balancing", "push and email campaign reporting", "vulnerability scanning",
}

CERTIFICATIONS = {
    "AWS Certified Cloud Practitioner",
    "AWS Certified DevOps Engineer - Associate",
    "AWS Certified Solutions Architect - Professional",
    "Adobe Campaign Classic Certified Professional",
    "Adobe Journey Optimizer Practitioner",
    "Certified Information Systems Security Professional",
    "Certified Kubernetes Application Developer",
    "Certified Scrum Master",
    "Google Analytics Certification",
    "Oracle Certified Professional, Java SE",
    "Power BI Data Analyst Associate",
    "Salesforce Certified Marketing Cloud Administrator",
    "Salesforce Certified Marketing Cloud Email Specialist",
    "Salesforce Data Cloud Consultant",
}

INDUSTRIES: set[str] = set()


def extract_matches(full_text: str, vocab: set[str]) -> list[str]:
    """Deterministic substring match against a controlled vocabulary term —
    no invented values, only terms that literally appear in the resume text."""
    return sorted(term for term in vocab if term.lower() in full_text.lower())
