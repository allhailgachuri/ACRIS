# ACRIS: A Beginner-Friendly Guide

## What is ACRIS?

**ACRIS** (AI-Powered Credit Risk Intelligence System) is a web app that helps a lending team review loan applications. It estimates the chance that an applicant might fail to repay, explains some of the factors behind that estimate, and helps staff monitor risk after applications are assessed.

Think of it as a decision-support assistant: it organizes information and offers a risk estimate, but a person makes the final lending decision.

## The problem it addresses

Lenders may receive many applications, each with details such as income, loan amount, and repayment history. Reviewing them manually can take time and make it harder to apply a consistent process. A risk-scoring system can help staff:

- review applications in a consistent way;
- identify applications that may need closer attention;
- understand which recorded factors influenced a risk estimate; and
- monitor a group of loans for changes or warning signs.

ACRIS is a prototype of that kind of workflow. It does not replace a lender's policies, professional judgement, or legal obligations.

## How it works

```text
Application details
        |
        v
ACRIS estimates default risk
        |
        +--> Risk score, probability, and risk tier
        +--> Factors that influenced the estimate
        +--> Suggestions for what could improve the estimate
        |
        v
A credit officer reviews the information and records a decision
        |
        v
ACRIS can monitor the portfolio and raise risk alerts
```

### A few terms in plain English

- **Probability of default (PD):** the model's estimate of the chance that a borrower will not repay. It is an estimate, not a promise or certainty.
- **Risk score:** ACRIS also presents a score from 0 to 1,000. The score and the estimated probability are different ways of presenting model output.
- **Risk tier:** the app groups estimated risk into Low, Medium, High, or Very High bands. The default PD boundaries are 5%, 15%, and 30%.
- **Explanation:** ACRIS uses SHAP-based explanations to show factors that contributed to a model estimate. These describe the model's reasoning; they do not prove that a factor caused a borrower to default.
- **Counterfactual suggestion:** a “what might improve this result?” style of analysis. It explores changes to inputs that could change the model's estimate; it is not a promise that a lender will approve an application.

## Main features

| Feature | What it does |
|---|---|
| Application scoring | Estimates risk, presents a score and tier, and suggests a next step for staff to consider. |
| Explainability | Shows important positive and negative factors behind a score in more understandable language. |
| What-if suggestions | Explores how changed application details could affect the model's estimate. |
| Batch scoring | Lets an authorized user submit several records for scoring together. |
| Risk dashboards and alerts | Helps risk teams review the loan portfolio, acknowledge alerts, and investigate changes. |
| Model monitoring | Tracks measures of data or model drift and can start a challenger-model training job when performance signals change. |
| Human review | A credit officer records the actual decision and a reason; the model's recommendation is not the final decision. |
| Roles and audit history | Provides role-specific screens and records important actions for review. The project also includes password controls, retention tools, encrypted application inputs, and backups. |

The app has five roles: Credit Officer, Risk Manager, Data Scientist, Compliance Officer, and Administrator. Each role is intended for a different part of the assessment and oversight process.

## What stands out about this project?

The ideas behind ACRIS—risk scoring, explanations, alerts, and user permissions—also exist in commercial financial software. What stands out here is that the prototype brings several stages together in one small, locally runnable project:

1. score an application;
2. show an explanation and a what-if suggestion;
3. let a person record and justify the final decision; and
4. demonstrate portfolio alerts, model monitoring, and audit features.

That makes it useful for learning and demonstration. It should not be read as a claim that the features are unique to ACRIS or that the prototype has the scale, integrations, validation, or certifications of a production banking platform.

## Examples of real-world systems in a similar area

These are examples, not direct equivalents or endorsements. Commercial products can have different customers, workflows, integrations, and capabilities.

| System | Similarity to ACRIS |
|---|---|
| [Zest AI](https://www.zest.ai/) | Its official site describes credit-underwriting and lending-intelligence products, including credit decisioning and portfolio-related capabilities. |
| [FICO Origination Manager](https://www.fico.com/en/products/fico-origination-manager) | A commercial product in the loan-origination and credit-decisioning area. |
| [Experian PowerCurve](https://www.experian.com/business/solutions/powercurve) | A commercial decisioning platform used in financial-services workflows. |

These products are designed for real organizations and may integrate with their data providers and lending systems. ACRIS is a smaller prototype and does not provide equivalent production services.

## Important limitations

**Do not use the current model as the sole basis for real lending decisions.** The project documentation identifies important limits:

- The model was trained on a public credit-risk dataset, not data from a Kenyan lender. The currency and population represented by that dataset may not match the app's local context.
- The model uses 28 input features. The design requirements called for more, and some intended bureau or alternative-data connections are simulated; they are not real provider integrations and are not used by the model.
- Results measured on the project's test dataset do not establish how the model will perform on a different population or in a real lending operation.
- The project has not had a penetration test. Some production requirements and performance targets are not met or have not been verified.
- Explanations and recommendations can be wrong or incomplete. Human review, appropriate validation, fairness review, privacy protections, and legal compliance are still necessary.

In short: ACRIS demonstrates how a credit-risk workflow can be organized, but it is not a validated or production-ready lending system.

## Further reading

- [Project README](README.md) — setup, user roles, and feature overview.
- [Quick reference guide](docs/QUICK_REFERENCE_GUIDE.md) — how users work through common tasks.
- [Model card](docs/MODEL_CARD.md) — training data, evaluation, intended use, and model limitations.
- [Requirements traceability](docs/REQUIREMENTS_TRACEABILITY.md) — implementation status and known gaps.

