# Limitations and open issues

1. **Synthetic data only.** The generator is seasonal and trending by construction. The held-out pooled WAPE (13.8% vs 22.7% for a naive last-week forecast, 792 pairs) describes *this synthetic data*, not real demand. No accuracy improvement, adoption or savings is claimed.
2. **Systematic under-forecast.** Held-out bias is −7.4%, because moving averages lag the generator's upward trend. HG-010 (16.5% vs 16.1%) and the intermittent HG-012 (212% vs 161%) lose to the naive baseline. This is reported, not tuned away.
3. **Intermittent items** are served poorly by the three baseline methods (HG-007 WAPE 96%). A Croston-type method, or a service-level target, would be the next step.
4. **Simple inventory policy.** One distribution centre, weekly buckets, backorders rather than lost sales, and a fixed safety stock that is not derived from forecast error. No MOQ, capacity, shelf life or supplier-reliability modelling. The 8-week projection assumes no further orders after this week's review.
5. **Unconstrained demand is given.** Real data would need a correction for demand censored by stockouts.
6. **AI evaluation is small and hand-written** (33 notes; N33 was added in the redesign phase as an unseen case). Recorded Claude answers come from the same model session that wrote the labels, so they are not an independent accuracy measure. Real supplier messages are messier: free-form dates, attachments, several lines at once, other languages. The guard handles one PO line per message by design.
7. **The deterministic screen is conservative.** For example, a genuine note that contains a tracking link, or the word "cancel", is blocked as a whole. The planner can still make the change by hand.
8. **Live AI depends on a free tier.** Google's quotas, model availability and API shape can change. When live calls fail, the app falls back to recorded answers or the file workflow and says so. The app-level daily cap protects the quota but also limits visitors.
9. **Recorded demo answers are tied to exact prompts.** A recorded answer exists only for the built-in notes against the baseline data. Any other note needs Live AI or the file workflow.
10. **No OTIF**, because there are no order-level commitments or delivery evidence.
11. **Single-session scenarios.** There is no login, persistence or audit trail across sessions. A browser refresh starts a new session and resets the scenario, by design for a public demo. The decision trail on the audit page covers the current session only.
12. **No confidence scores.** The model does not produce calibrated confidence, so none is shown. Trust comes from the deterministic checks and the planner's confirmation instead.
13. **Order value is not a business outcome.** Additional purchasing after a delay is the cost of protecting service, not a saving, and lost revenue is not estimated (there is no price or margin data).
14. **UI styling relies on a little custom CSS** (badges, chips, stepper, wrapping KPI cards) keyed to Streamlit's stable `data-testid` attributes and our own container keys. A future Streamlit release could change these; the app still works, but may look plainer.
15. **Streamlit Community Cloud resources are limited.** Cold starts after inactivity take a while, and many simultaneous visitors share one small container.
