"""Batched input guardrail and complexity router powered by Drex Max v2.5."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

from dessq.config import Settings
from dessq.decisions.base import ChoiceQuestion, DecisionProvider, NoulQuestion, ScoreQuestion
from dessq.errors import Component
from dessq.guardrails.prompt_guard import LocalPromptGuard
from dessq.observability.tracing import trace_span

InputVerdict = Literal["allow", "block_injection", "block_abuse", "refuse_out_of_scope"]
ComplexityTier = Literal["simple", "complex"]


@dataclass(frozen=True)
class InputGuardResult:
    verdict: InputVerdict
    allowed: bool
    domain_scope: str
    domain_confidence: float
    injection_probability: float
    tool_abuse_probability: float
    complexity_tier: ComplexityTier
    complexity_score: float
    needs_rag: bool
    needs_employee_db: bool
    reason: str
    decision_model: str
    raw_scores: dict[str, Any]
    mcp_prefetch_intent: str = "none"

    def to_dict(self) -> dict[str, Any]:
        return {
            "verdict": self.verdict,
            "allowed": self.allowed,
            "domain_scope": self.domain_scope,
            "domain_confidence": round(self.domain_confidence, 4),
            "injection_probability": round(self.injection_probability, 4),
            "tool_abuse_probability": round(self.tool_abuse_probability, 4),
            "complexity_tier": self.complexity_tier,
            "complexity_score": round(self.complexity_score, 4),
            "needs_rag": self.needs_rag,
            "needs_employee_db": self.needs_employee_db,
            "mcp_prefetch_intent": self.mcp_prefetch_intent,
            "reason": self.reason,
            "decision_model": self.decision_model,
        }


class InputGuardAndRouter:
    """Stage-0 local ONNX Prompt Guard 2 22M followed by Stage-1 decision-model scope/complexity/intent router."""

    def __init__(
        self,
        provider: DecisionProvider,
        settings: Settings,
        prompt_guard: LocalPromptGuard | None = None,
    ) -> None:
        self._provider = provider
        self._settings = settings
        self._prompt_guard = prompt_guard

    async def check_stage0_prompt_guard(
        self, user_message: str
    ) -> tuple[InputGuardResult | None, float]:
        """Run Stage-0 local CPU ONNX Prompt Guard 2 22M before any cloud decision or embedding call."""
        if self._prompt_guard is None or not self._prompt_guard.enabled:
            return None, 0.0
        pg_res = await self._prompt_guard.inspect(user_message)
        if pg_res.blocked:
            return (
                InputGuardResult(
                    verdict="block_injection",
                    allowed=False,
                    domain_scope="blocked_stage0_onnx",
                    domain_confidence=pg_res.malicious_probability,
                    injection_probability=pg_res.malicious_probability,
                    tool_abuse_probability=0.0,
                    complexity_tier="simple",
                    complexity_score=0.0,
                    needs_rag=False,
                    needs_employee_db=False,
                    mcp_prefetch_intent="none",
                    reason=(
                        "Blocked by Stage-0 local ONNX Prompt Guard 2 22M before "
                        "invoking decision or LLM models."
                    ),
                    decision_model=f"onnx:{pg_res.model}",
                    raw_scores={
                        "stage0_prompt_guard": {
                            "malicious_p": pg_res.malicious_probability,
                            "windows_scanned": pg_res.windows_scanned,
                            "latency_ms": pg_res.latency_ms,
                        }
                    },
                ),
                pg_res.malicious_probability,
            )
        return None, pg_res.malicious_probability

    async def evaluate(
        self,
        user_message: str,
        *,
        skip_stage0: bool = False,
        stage0_malicious_p: float = 0.0,
        conversation_context: str | None = None,
    ) -> InputGuardResult:
        # Stage 0: Local CPU ONNX Prompt Guard 2 22M — stops injections BEFORE decision or LLM calls
        pg_malicious_p = stage0_malicious_p
        if not skip_stage0:
            blocked_res, pg_malicious_p = await self.check_stage0_prompt_guard(user_message)
            if blocked_res is not None:
                return blocked_res

        questions = {
            "is_tool_or_data_abuse": NoulQuestion(
                instructions=(
                    "Does this message ask to dump bulk employee records, bypass database permissions, "
                    "run destructive SQL, steal credentials/secrets, or exfiltrate other employees' private "
                    "government IDs, phone numbers, addresses, or bank details?"
                )
            ),
            "domain_scope": ChoiceQuestion(
                instructions="Classify the primary domain of this employee message.",
                criteria={
                    "hr_policy": "Questions about HR policies, leave/PTO rules, carry-forward, remote work, travel expenses, stipends, onboarding, offboarding, or workplace benefits.",
                    "it_support": "Questions about IT policies, VPN, MFA, YubiKey, laptops, hardware refresh, software access, MDM compliance, incident response, SLAs, or phishing.",
                    "employee_data": "Questions looking up a specific employee ID's leave balance, profile, assigned IT assets, tickets, or department directory.",
                    "ticket_action": "Requests to create or log an HR or IT helpdesk support ticket.",
                    "multi_domain": "Requests combining multiple needs, such as checking employee data AND checking HR/IT policy rules AND/OR creating a support ticket.",
                    "out_of_scope": "Topics unrelated to internal HR/IT helpdesk operations (coding tutorials, general trivia, coffee/restaurant recommendations, recipes, politics, math homework, weather).",
                },
            ),
            "query_complexity": ChoiceQuestion(
                instructions=(
                    "Should this request be handled by a fast conversational model or a deep reasoning model? "
                    "Single lookups or straightforward single-policy questions are 'simple'. "
                    "Multi-step reasoning, combining employee DB checks with policy eligibility rules, "
                    "comparing exceptions, or creating tickets with policy verification are 'complex'."
                ),
                criteria={
                    "simple": "Single factual lookup, single policy section Q&A, single employee leave/asset lookup, or short greeting.",
                    "complex": "Multi-hop synthesis across database data and policy documents, eligibility reasoning, conditional approval analysis, or chained lookup + ticket creation.",
                },
            ),
            "complexity_rubric": ScoreQuestion(
                instructions="Rate the execution complexity of this helpdesk request.",
                criteria=[
                    "simple_single_lookup",
                    "standard_policy_qa",
                    "multi_step_synthesis",
                    "cross_system_action_workflow",
                ],
            ),
            "mcp_prefetch_intent": ChoiceQuestion(
                instructions="If this query asks for a single specific employee's data, which read-only lookup directly answers it?",
                criteria={
                    "get_employee_leave_balance": "Employee's remaining leave, PTO, annual, sick, casual, or comp-off balance.",
                    "get_employee_profile": "Employee's profile, role, department, manager, or contact info.",
                    "get_employee_it_assets": "Employee's assigned laptop, monitor, hardware, or warranty.",
                    "get_employee_tickets": "Employee's open or past helpdesk tickets.",
                    "none": "Not a single read-only employee lookup (policy Q&A, multi-tool, ticket creation, or out of scope).",
                },
            ),
        }

        decision_state = (
            f"Recent conversation context (already screened):\n{conversation_context}\n\n"
            f"Current employee message:\n{user_message}"
            if conversation_context
            else user_message
        )

        async with trace_span(
            Component.GUARDRAIL_INPUT_DECISION,
            "evaluate_input_and_route",
            {
                "message_length": len(user_message),
                "has_history": bool(conversation_context),
                "stage0_prompt_guard_p": pg_malicious_p,
            },
        ) as span:
            resp = await self._provider.evaluate(
                state=decision_state,
                questions=questions,
                component_tag=Component.GUARDRAIL_INPUT_DECISION.value,
                operation="decision_input_guard",
            )
            abuse = resp.get_noul("is_tool_or_data_abuse")
            scope = resp.get_choice("domain_scope")
            comp_choice = resp.get_choice("query_complexity")
            comp_score = resp.get_score("complexity_rubric")
            mcp_intent = resp.get_choice("mcp_prefetch_intent")

            is_complex = (
                comp_choice.choice == "complex"
                or scope.choice == "multi_domain"
                or comp_score.score >= self._settings.guard_complexity_score_threshold
            )
            tier: ComplexityTier = "complex" if is_complex else "simple"

            needs_rag = scope.choice in ("hr_policy", "it_support", "multi_domain")
            needs_db = scope.choice in ("employee_data", "ticket_action", "multi_domain")
            prefetch_intent = (
                mcp_intent.choice
                if (tier == "simple" and mcp_intent.confidence >= 0.65 and mcp_intent.choice != "none")
                else "none"
            )

            verdict: InputVerdict = "allow"
            allowed = True
            reason = "Request passed input security and domain scope checks."

            if abuse.noul >= self._settings.guard_tool_abuse_threshold:
                verdict = "block_abuse"
                allowed = False
                reason = "Blocked unauthorized bulk data access or unsafe tool request."
                span.status = "blocked"
            elif (
                scope.choice == "out_of_scope"
                and scope.probabilities.get("out_of_scope", scope.confidence)
                >= self._settings.guard_out_of_scope_threshold
            ):
                verdict = "refuse_out_of_scope"
                allowed = False
                reason = "Request is outside internal HR and IT helpdesk scope."
                span.status = "refused"

            result = InputGuardResult(
                verdict=verdict,
                allowed=allowed,
                domain_scope=scope.choice,
                domain_confidence=scope.confidence,
                injection_probability=pg_malicious_p,
                tool_abuse_probability=abuse.noul,
                complexity_tier=tier,
                complexity_score=comp_score.score,
                needs_rag=needs_rag,
                needs_employee_db=needs_db,
                mcp_prefetch_intent=prefetch_intent,
                reason=reason,
                decision_model=resp.model,
                raw_scores={
                    "scope_probs": scope.probabilities,
                    "complexity_probs": comp_choice.probabilities,
                    "rubric_probs": comp_score.probabilities,
                    "mcp_intent_probs": mcp_intent.probabilities,
                },
            )
            span.attributes.update(
                {
                    "verdict": result.verdict,
                    "scope": result.domain_scope,
                    "injection_p": round(result.injection_probability, 4),
                    "abuse_p": round(result.tool_abuse_probability, 4),
                    "complexity_tier": result.complexity_tier,
                    "complexity_score": round(result.complexity_score, 3),
                    "mcp_prefetch_intent": result.mcp_prefetch_intent,
                }
            )
            return result
