# Cupel docs

Start with the pipelines guide; the rest is grouped by what you want to know.

## Start here

- [Pipelines](pipelines.md): what each scheduled job does, when it runs and what it updates

## How Cupel works

- [Screener architecture](stock_screener_system_architecture.md): the scoring run end to end
- [Model methodology](model_methodology.md): how a company is scored, and the evidence for it
- [Announcement categories](announcement_categories.md): how NSE announcements are sorted
- [Company figures](company_facts_design.md): operating figures read from calls and decks
- [Figure accuracy](figure_accuracy_design.md): how each figure is put on the right product, and the hand checks
- [Growth filings](growth_filings_design.md): what orders, plants and deals filed at the exchange state, kept for good
- [Figure audit](figure_audit_design.md): how right the figures are over every company, checked daily and scored weekly
- [Industries](industries_design.md): industry and sub-industry pages
- [No published ranking](no_published_ranking.md): why viewers see "Your score" and not the model's rank

## Working on the code

- [Development guidelines](development_guidelines.md): branches, workflows and cleanup
- [Static pages plan](static_pages_plan.md): making every page open fast
- [D1 migration plan](d1_migration_plan.md) and [status, 1 Dec 2026](d1_migration_status.md)

## Product and business

- [Commercialisation readiness](commercialisation_readiness.md): what a paid product needs
- [Why people come back](engagement_psychology.md): notes on engagement
- [Watchlist alert email](watchlist_alerts_plan.md): proposed, 26 Nov 2026

## Research on other products

- [aayq's chart against ours](chart_parity.md)
- [StockScans filter list](stockscans_filter_catalog.md)
- [Regulatory data for banks and insurers](financial_regulatory_data_feed_scope.md)

## Audits and incidents


## Model studies

Each rule was written down before its result was known.

- [Model 5.0 review](Review/model_review.md), [the P0 question](Review/p0.md) and [its plan](Review/p0_implementation_plan.md)
- [P1: growth weighting](Review/p1_growth_reweight_preregistration.md)
- [P2: relative-strength gates](Review/p2_relative_strength_gate_preregistration.md)
- [P3: entry timing](Review/p3_stage_timing_preregistration.md)
- [P4: why timing lost](Review/p4_stage_diagnostics.md)
- [P5: stage as an exit rule](Review/p5_stage_overlay_preregistration.md)
- [P6: illiquid and odd-data names](Review/p6_rank_hygiene_preregistration.md)
- [P7: capping the drawdown](Review/p7_drawdown_rules_preregistration.md)
- [P8: trailing stop](Review/p8_trailing_stop_forward_preregistration.md)
- [P11: group relative strength](Review/p11_group_rs_preregistration.md)
- [P12: announcements](Review/p12_announcements_preregistration.md)
- [Returns filter study](Review/returns_filter_study_2026-09-27.pdf)

## Older plans

- [Transcript sentiment plan, v3.0](implementation_plan.md)
