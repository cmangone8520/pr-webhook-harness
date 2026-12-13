Feature: Developer tooling
  The sample-event script and the example plugin work as the README documents.

  Scenario: send_test_event signs and posts the sample payload
    Given GITHUB_WEBHOOK_SECRET is "change-me"
    And a harness at "http://harness.test/webhook" answers 202
    When I run "send_test_event.py --url http://harness.test/webhook"
    Then it exits with code 0
    And the harness received a "pull_request" event signed with "change-me"

  Scenario: send_test_event fails when the harness rejects the event
    Given GITHUB_WEBHOOK_SECRET is "wrong-secret"
    And a harness at "http://harness.test/webhook" answers 401
    When I run "send_test_event.py --url http://harness.test/webhook"
    Then it exits with code 1
    And it prints "401"

  Scenario: send_test_event refuses to run without a secret
    When I run "send_test_event.py"
    Then it exits with code 1
    And it reports "GITHUB_WEBHOOK_SECRET is not set"

  Scenario: The example comment handler thanks the PR author
    Given HANDLERS is "log,examples.comment_handler:CommentHandler" and GITHUB_TOKEN is set
    And GitHub accepts issue comments
    When the configured handlers process a "opened" event
    Then every handler succeeded
    And GitHub received the comment "Thanks for the PR, @octocat!" on "octo-org/octo-repo#42"

  Scenario: The example comment handler only runs on new PRs
    Given HANDLERS is "log,examples.comment_handler:CommentHandler" and GITHUB_TOKEN is set
    And GitHub accepts issue comments
    When the configured handlers process a "synchronize" event
    Then only "log" ran
    And no comment was posted
