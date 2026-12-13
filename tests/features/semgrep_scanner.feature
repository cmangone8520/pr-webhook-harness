Feature: Semgrep scanner
  Semgrep runs as a subprocess over PR files copied into a temporary directory. Anything that
  goes wrong is raised for the handler to note, never swallowed.

  Scenario: A missing Semgrep binary is reported as unavailable
    Given Semgrep is not installed
    When the scanner scans "app.py"
    Then the scan fails with "ScannerUnavailableError"

  Scenario: Nothing to scan returns no findings without starting Semgrep
    Given a fake Semgrep that reports nothing
    When the scanner scans no files
    Then the scan returns no findings
    And Semgrep was not started

  Scenario: Paths escaping the scan directory are never scanned
    Given a fake Semgrep that reports nothing
    When the scanner scans "../evil.py"
    Then the scan returns no findings
    And Semgrep was not started

  Scenario: A Semgrep run past its timeout is killed
    Given a fake Semgrep that hangs
    And a scan timeout of 0.5 seconds
    When the scanner scans "app.py"
    Then the scan fails with "TimeoutError"

  Scenario: A Semgrep crash surfaces its exit code and stderr
    Given a fake Semgrep that exits with code 2 printing "invalid rule pack"
    When the scanner scans "app.py"
    Then the scan fails with "RuntimeError" saying "semgrep exited with 2: invalid rule pack"

  Scenario: Semgrep findings are parsed from its JSON output
    Given a fake Semgrep that reports "rule.a" on "app.py" line 1
    When the scanner scans "app.py"
    Then the scan returns "rule.a" on "app.py" line 1
    And Semgrep was run with "--config p/test" on "app.py"
