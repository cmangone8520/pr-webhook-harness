Feature: Configuration and the event model

  Scenario: Settings are read from the environment once and cached
    Given the environment sets HANDLERS to "log, forward"
    When the settings are loaded twice
    Then both loads return the same settings
    And the handler specs are "log" and "forward"

  Scenario: A wildcard PR_ACTIONS accepts every pull_request action
    Given PR_ACTIONS is "*"
    Then no action filter is applied
    And a handler without its own filter accepts a "closed" event

  Scenario: The event exposes the repository owner and name
    Given a "opened" event for the sample PR
    Then the event's owner is "octo-org" and its repo is "octo-repo"

  Scenario: The log handler logs a one-line PR summary
    Given a "opened" event for the sample PR
    When the log handler handles it
    Then the log says "pull_request opened octo-org/octo-repo#42 by octocat"
