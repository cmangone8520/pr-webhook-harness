Feature: Incremental re-review on push
  After its first review a handler only reviews commits pushed since then, and skips pushes
  that bring it nothing new.

  Background:
    Given the code review handler posts as "bot"

  Scenario: A push to a PR whose diff is empty is skipped
    Given the PR diff is empty
    When the handler reviews a "synchronize" event
    Then the model was not called
    And no review was posted

  Scenario: A push whose head commit was already reviewed is skipped
    Given "bot" already reviewed the head commit
    When the handler reviews a "synchronize" event
    Then the model was not called
    And no review was posted

  Scenario: A push that only touches files outside the PR is skipped
    Given "bot" reviewed an earlier commit and the push only touches "vendor.py"
    When the handler reviews a "synchronize" event
    Then the model was not called
    And no review was posted

  Scenario: Shutting down the handler closes its HTTP clients
    When the handler is shut down
    Then its GitHub and OpenAI clients are closed
