Feature: Webhook ingestion
  GitHub pull_request webhooks are size-limited, signature-checked, de-duplicated and
  dispatched to the configured handlers in the background.

  Scenario: A signed "PR opened" webhook is reviewed end to end
    Given the harness runs the code review handler against mocked GitHub and OpenAI
    And the model submits a review with one finding on "app.py" line 3
    When GitHub delivers a signed "opened" webhook with delivery id "e2e-1"
    Then the response status is 202
    And the response lists the handlers "code_review"
    And exactly one review was posted, with an inline comment on "app.py" line 3

  Scenario: A body over the size limit without Content-Length is rejected
    Given the setting "max_webhook_bytes" is "100"
    And the harness is running with a recording handler
    When a 200-byte body is streamed without a Content-Length header
    Then the response status is 413
    And the recording handler received 0 events

  Scenario: An unsigned delivery is not remembered as seen
    Given the harness is running with a recording handler
    When a webhook with delivery id "d-1" arrives without a signature
    Then the response status is 401
    When GitHub delivers a signed "opened" webhook with delivery id "d-1"
    Then the response status is 202
    And the recording handler received 1 event

  Scenario: A redelivery is dropped inside the replay window and processed after it
    Given the setting "webhook_replay_ttl_seconds" is "60"
    And the harness is running with a recording handler
    When GitHub delivers a signed "opened" webhook with delivery id "d-2"
    And GitHub redelivers "d-2" 30 seconds after the first delivery
    Then the response says "duplicate delivery"
    When GitHub redelivers "d-2" 61 seconds after the first delivery
    Then the response status is 202
    And the recording handler received 2 events

  Scenario: Shutting down the harness closes every handler
    Given the harness is running with a recording handler
    When the harness shuts down
    Then the recording handler was closed once

  Scenario: The uvicorn factory builds the app from the environment
    Given the environment sets a webhook secret and HANDLERS "log"
    When uvicorn calls the prharness.main:app factory
    Then GET /health returns status "ok"
