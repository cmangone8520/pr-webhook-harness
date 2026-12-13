Feature: Review precision reporting
  The precision report follows each AI inline comment to its outcome through GitHub GraphQL.

  Scenario: Every PR is selected when fewer than the limit exist
    Given the repository's PRs are "3, 2"
    When up to 10 merged PRs are selected
    Then the selected PRs are "3, 2"

  Scenario: A PR without AI reviews is skipped without fetching its threads
    Given PR 5 has only human reviews
    When the outcomes of PR 5 are collected
    Then there are no outcomes
    And GitHub was queried 1 time

  Scenario: Review threads without comments are ignored
    Given PR 5 has an AI review and a review thread with no comments
    When the outcomes of PR 5 are collected
    Then there are no outcomes
    And GitHub was queried 2 times

  Scenario: One failing PR cancels the other fetches
    Given PR 1 fails to load and PR 2 loads slowly
    When the outcomes of PRs 1 and 2 are collected
    Then collecting fails with "boom"
    And the fetch of PR 2 was cancelled

  Scenario: The CLI prints a markdown precision report
    Given GITHUB_TOKEN is set
    And PR 7 has one AI comment that was fixed
    When I run "precision_report.py o/r --pr 7"
    Then it exits with code 0
    And it prints "1 inline comments across 1 PRs."
    And it prints "| code quality review | 1 | 1 |"

  Scenario: The CLI selects recent PRs and prints JSON records
    Given GITHUB_TOKEN is set
    And PR 7 has one AI comment that was fixed
    When I run "precision_report.py o/r --since 2026-01-01 --limit 5 --json"
    Then it exits with code 0
    And it prints 1 JSON record for PR 7 with outcome "fixed"

  Scenario: The CLI refuses to run without a token
    When I run "precision_report.py o/r"
    Then it exits with code 1
    And it reports "GITHUB_TOKEN is not set"
