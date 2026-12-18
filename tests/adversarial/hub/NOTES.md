# Adversarial hub contract run

Command, from the repo root on `grok/hub-attack`:

    python -m unittest discover -s tests/adversarial/hub -p "test_*.py" -v

`app.hub_routes` is not on this branch, so the module skips. The same command runs the attacks once the hub is present.

```
test_answer_is_delivered_exactly_once (test_hub_contract.HubContract.test_answer_is_delivered_exactly_once) ... skipped 'app.hub_routes cannot be imported; the hub implementation is not on this branch. These tests attack only the frozen contract and run when the hub lands.'
test_answering_a_question_twice_is_409 (test_hub_contract.HubContract.test_answering_a_question_twice_is_409) ... skipped 'app.hub_routes cannot be imported; the hub implementation is not on this branch. These tests attack only the frozen contract and run when the hub lands.'
test_bridge_cannot_post_events_for_another_agents_task (test_hub_contract.HubContract.test_bridge_cannot_post_events_for_another_agents_task) ... skipped 'app.hub_routes cannot be imported; the hub implementation is not on this branch. These tests attack only the frozen contract and run when the hub lands.'
test_cancel_appears_in_the_work_cancel_list (test_hub_contract.HubContract.test_cancel_appears_in_the_work_cancel_list) ... skipped 'app.hub_routes cannot be imported; the hub implementation is not on this branch. These tests attack only the frozen contract and run when the hub lands.'
test_clara_cannot_answer_a_team_question (test_hub_contract.HubContract.test_clara_cannot_answer_a_team_question) ... skipped 'app.hub_routes cannot be imported; the hub implementation is not on this branch. These tests attack only the frozen contract and run when the hub lands.'
test_client_question_only_clara_may_answer (test_hub_contract.HubContract.test_client_question_only_clara_may_answer) ... skipped 'app.hub_routes cannot be imported; the hub implementation is not on this branch. These tests attack only the frozen contract and run when the hub lands.'
test_done_without_claim_is_refused (test_hub_contract.HubContract.test_done_without_claim_is_refused) ... skipped 'app.hub_routes cannot be imported; the hub implementation is not on this branch. These tests attack only the frozen contract and run when the hub lands.'
test_event_seq_is_strictly_increasing_without_gaps (test_hub_contract.HubContract.test_event_seq_is_strictly_increasing_without_gaps) ... skipped 'app.hub_routes cannot be imported; the hub implementation is not on this branch. These tests attack only the frozen contract and run when the hub lands.'
test_long_poll_wait_is_capped (test_hub_contract.HubContract.test_long_poll_wait_is_capped) ... skipped 'app.hub_routes cannot be imported; the hub implementation is not on this branch. These tests attack only the frozen contract and run when the hub lands.'
test_missing_or_wrong_bridge_token_is_403 (test_hub_contract.HubContract.test_missing_or_wrong_bridge_token_is_403) ... skipped 'app.hub_routes cannot be imported; the hub implementation is not on this branch. These tests attack only the frozen contract and run when the hub lands.'
test_move_is_refused_for_agent_tasks (test_hub_contract.HubContract.test_move_is_refused_for_agent_tasks) ... skipped 'app.hub_routes cannot be imported; the hub implementation is not on this branch. These tests attack only the frozen contract and run when the hub lands.'
test_seed_is_409_while_a_bridge_task_is_in_progress (test_hub_contract.HubContract.test_seed_is_409_while_a_bridge_task_is_in_progress) ... skipped 'app.hub_routes cannot be imported; the hub implementation is not on this branch. These tests attack only the frozen contract and run when the hub lands.'
test_state_has_every_contract_field (test_hub_contract.HubContract.test_state_has_every_contract_field) ... skipped 'app.hub_routes cannot be imported; the hub implementation is not on this branch. These tests attack only the frozen contract and run when the hub lands.'
test_work_is_not_handed_to_a_busy_agent (test_hub_contract.HubContract.test_work_is_not_handed_to_a_busy_agent) ... skipped 'app.hub_routes cannot be imported; the hub implementation is not on this branch. These tests attack only the frozen contract and run when the hub lands.'

----------------------------------------------------------------------
Ran 14 tests in 0.002s

OK (skipped=14)
```
