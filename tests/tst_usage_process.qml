import QtQuick
import QtTest

Item {
  id: harness
  width: 400
  height: 800

  Loader {
    id: widgetLoader
    anchors.fill: parent
  }

  function find(rootItem, predicate) {
    if (!rootItem) return null
    if (predicate(rootItem)) return rootItem
    var data = rootItem.data || []
    for (var i = 0; i < data.length; i++) {
      var found = find(data[i], predicate)
      if (found) return found
    }
    return null
  }

  TestCase {
    name: "UsageProcess"
    when: windowShown

    function widget() {
      return widgetLoader.item
    }

    function usageProcess() {
      return harness.find(widget(), function(item) {
        return item.command !== undefined && item.command.indexOf("--usage") >= 0
      })
    }

    function quotaProcess() {
      return harness.find(widget(), function(item) {
        return item.command !== undefined && item.command.indexOf("--usage") < 0
      })
    }

    function initTestCase() {
      widgetLoader.setSource(Qt.resolvedUrl("../BarWidget.qml"),
        { settings: { enabledProviders: ["claude", "codex"] } })
      verify(widget() !== null)
      verify(usageProcess() !== null)
    }

    function cleanup() {
      usageProcess().running = false
    }

    function test_default_on_starts_the_usage_scan() {
      var process = usageProcess()
      widget().settings = { localUsage: true, enabledProviders: ["claude", "codex"] }
      process.starts = 0
      widget().refreshUsage()
      compare(process.running, true)
      compare(process.starts, 1)
      compare(process.command, ["python3", widget().script, "--usage",
                                "--provider", "claude", "--provider", "codex"])
    }

    function test_toggle_off_runs_no_process() {
      var process = usageProcess()
      process.running = false
      process.starts = 0
      widget().settings = { localUsage: false, enabledProviders: ["claude", "codex"] }
      widget().refreshUsage()
      compare(widget().localUsage, false)
      compare(process.running, false)
      compare(process.starts, 0)
    }

    function test_toggle_off_cancels_a_running_scan() {
      var process = usageProcess()
      widget().settings = { localUsage: true, enabledProviders: ["claude"] }
      widget().refreshUsage()
      compare(process.running, true)
      widget().settings = { localUsage: false, enabledProviders: ["claude"] }
      compare(widget().localUsage, false)
      compare(process.running, false)
    }

    function test_stream_output_updates_usage() {
      var process = usageProcess()
      widget().settings = { localUsage: true, enabledProviders: ["claude"] }
      widget().usage = null
      widget().refreshUsage()
      process.emitStream(JSON.stringify({ usage: { scanning: false, windows: { "7d": { tokens: 12 } } } }))
      compare(widget().usage.windows["7d"].tokens, 12)
    }

    function test_budget_cut_scan_follows_up() {
      var process = usageProcess()
      var followUp = harness.find(widget(), function(item) { return item.interval === 5000 })
      widget().settings = { localUsage: true, enabledProviders: ["claude"] }
      process.running = false
      widget().refreshUsage()
      process.emitStream(JSON.stringify({ usage: { scanning: false, windows: {} } }))
      compare(followUp.running, false)
      process.emitStream(JSON.stringify({ usage: { scanning: true, windows: {} } }))
      compare(followUp.running, true)
      process.running = false
      process.starts = 0
      followUp.triggered()
      compare(process.starts, 1)
      followUp.stop()
    }

    function test_failed_scan_keeps_the_last_windows() {
      var process = usageProcess()
      widget().settings = { localUsage: true, enabledProviders: ["claude"] }
      process.running = false
      widget().refreshUsage()
      process.emitStream(JSON.stringify({ usage: { scanning: false, windows: { "7d": { tokens: 12 } } } }))
      process.emitStream(JSON.stringify({ usage: { scanning: false, error: "database is locked" } }))
      compare(widget().usage.windows["7d"].tokens, 12)
      compare(widget().usage.error, "database is locked")
    }

    function test_follow_up_stops_on_selection_change_and_toggle_off() {
      var followUp = harness.find(widget(), function(item) { return item.interval === 5000 })
      widget().settings = { localUsage: true, enabledProviders: ["claude"] }
      followUp.restart()
      widget().settings = { localUsage: true, enabledProviders: ["codex"] }
      compare(followUp.running, false)
      followUp.restart()
      widget().settings = { localUsage: false, enabledProviders: ["codex"] }
      compare(followUp.running, false)
    }

    function test_quota_exit_starts_a_scan_when_on() {
      var process = usageProcess()
      widget().settings = { localUsage: true, enabledProviders: ["claude"] }
      process.running = false
      process.starts = 0
      quotaProcess().exited(0, 0)
      compare(process.running, true)
      compare(process.starts, 1)
    }

    function test_quota_exit_runs_no_scan_when_off() {
      var process = usageProcess()
      widget().settings = { localUsage: false, enabledProviders: ["claude"] }
      process.running = false
      process.starts = 0
      quotaProcess().exited(0, 0)
      compare(process.running, false)
      compare(process.starts, 0)
    }

    function test_toggle_back_on_restarts_the_scan() {
      var process = usageProcess()
      widget().settings = { localUsage: true, enabledProviders: ["claude"] }
      widget().usage = { scanning: false, windows: {} }
      process.running = false
      widget().settings = { localUsage: false, enabledProviders: ["claude"] }
      compare(widget().usage, null)
      process.starts = 0
      widget().settings = { localUsage: true, enabledProviders: ["claude"] }
      wait(50)
      compare(process.running, true)
      compare(process.starts, 1)
    }

    function test_selection_change_restarts_the_scan() {
      var process = usageProcess()
      widget().settings = { localUsage: true, enabledProviders: ["claude"] }
      process.running = false
      widget().refreshUsage()
      compare(process.running, true)
      widget().settings = { localUsage: true, enabledProviders: ["codex"] }
      compare(process.running, false)
      compare(widget().usagePending, true)
      process.exited(0, 0)
      wait(50)
      compare(process.running, true)
      compare(process.command[4], "codex")
    }

    function test_fresh_cache_starts_the_first_scan() {
      var process = usageProcess()
      widget().settings = { localUsage: true, enabledProviders: ["claude"] }
      widget().usage = null
      widget().usageSelectionKey = ""
      widget().lastAttemptMs = Date.now()
      process.running = false
      process.starts = 0
      widget().refreshIfStale()
      wait(50)
      compare(process.running, true)
      compare(process.starts, 1)
    }

    function test_vertical_bar_stacks_providers_within_bar_width() {
      var button = harness.find(widget(), function(item) { return item.fixedHeight !== undefined })
      widget().rows = [
        { provider: "claude", name: "Claude", status: "ok", metrics: [{ label: "Session", percent: 40 }] },
        { provider: "codex", name: "Codex", status: "ok", metrics: [{ label: "Session", percent: 70 }] }
      ]
      compare(button.fixedHeight, -1)
      verify(button.fixedWidth > 0)
      widget().vertical = true
      compare(button.fixedWidth, -1)
      verify(button.fixedHeight > 0)
      var grid = harness.find(button, function(item) { return item.columns !== undefined })
      compare(grid.columns, 1)
      widget().vertical = false
      widget().rows = []
    }
  }
}
