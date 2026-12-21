import QtQuick
import QtQuick.Window
import Quickshell
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import "Model.js" as Model

// Details panel: one card per provider, one meter per metric. All state lives
// on the bar widget injected as hostWidget.
Panel {
  id: root
  moduleName: "io.github.nejcm.ai-usage"
  ipcTarget: "io.github.nejcm.ai-usage"
  manageIpc: false

  property var anchorItem: null
  property var hostWidget: null
  property double nowMs: Date.now()
  property bool settingsOpen: false
  property string tab: "limits"
  readonly property var barIdentity: hostWidget || root

  readonly property var rows: hostWidget ? hostWidget.displayRows : []
  readonly property bool refreshing: hostWidget ? hostWidget.refreshing : false
  readonly property string refreshedAt: hostWidget ? hostWidget.refreshedAt : ""
  readonly property bool localUsage: hostWidget ? hostWidget.localUsage === true : false
  readonly property color contentForeground: bar ? bar.barForeground : Commons.Color.foreground
  readonly property string contentFontFamily: bar ? bar.fontFamily : Style.font.family
  readonly property color dimForeground: Qt.darker(contentForeground, 1.5)

  function open() {
    root.settingsOpen = false
    root.tab = "limits"
    root.nowMs = Date.now()
    usageView.resetView()
    if (hostWidget && hostWidget.refreshIfStale)
      hostWidget.refreshIfStale()
    root.controller.show()
  }

  function showSettings(show) {
    root.settingsOpen = show
    scroll.contentY = 0
    backButton.forceActiveFocus()
  }

  onOpenedChanged: if (!opened)
    root.settingsOpen = false

  function switchPanel(direction) {
    if (root.bar && typeof root.bar.switchPanelFrom === "function")
      return root.bar.switchPanelFrom(root.barIdentity, direction)
    return false
  }

  function revealItem(item) {
    if (!item || !item.visible) return
    var position = item.mapToItem(content, 0, 0).y
    if (position < scroll.contentY) scroll.contentY = position
    else if (position + item.height > scroll.contentY + scroll.height)
      scroll.contentY = Math.min(Math.max(0, scroll.contentHeight - scroll.height), position + item.height - scroll.height)
  }

  // Keeps the reset countdowns live; Date.now() alone gives no binding dependency.
  Timer {
    interval: 30000
    repeat: true
    running: root.opened
    onTriggered: root.nowMs = Date.now()
  }

  KeyboardPanel {
    id: panel
    anchorItem: root.anchorItem
    owner: root.barIdentity
    bar: root.bar
    open: root.opened
    focusTarget: keyCatcher
    contentWidth: panel.fittedContentWidth(Style.space(340))
    contentHeight: panel.fittedContentHeight(header.height + Style.space(32) + (tabBar.visible ? tabBar.height : 0) + (root.settingsOpen ? settingsContent.implicitHeight : content.implicitHeight), Math.floor(panel.screenH * 0.6))

    PanelKeyCatcher {
      id: keyCatcher
      anchors.fill: parent
      blocked: root.settingsOpen
      Keys.onEscapePressed: root.close()
      onCloseRequested: root.close()
      onTabRequested: function (direction) {
        root.switchPanel(direction)
      }
      onMoveRequested: function (dx, dy) {
        if (!usageView.visible) return
        // A focused child consumes Return/Space before the catcher sees them.
        keyCatcher.forceActiveFocus()
        usageView.moveCursor(dx, dy)
        root.revealItem(usageView.cursorItem)
      }
      onTextKey: function (text) {
        if (text === "r" && root.hostWidget && root.hostWidget.refresh) root.hostWidget.refresh()
      }
      onActivateRequested: {
        if (usageView.visible && usageView.cursorActive && usageView.activateCursor()) return
        root.showSettings(true)
      }

      Column {
        anchors.fill: parent
        width: parent.width
        spacing: Style.space(16)

        Item {
          id: header
          width: parent.width
          height: Math.max(titleColumn.implicitHeight, headerActions.implicitHeight)

          Column {
            id: titleColumn
            anchors.left: parent.left
            anchors.verticalCenter: parent.verticalCenter
            spacing: Style.space(4)

            Text {
              textFormat: Text.PlainText
              text: root.settingsOpen ? "Settings" : "AI subscription usage"
              color: root.contentForeground
              font.family: root.contentFontFamily
              font.pixelSize: Style.font.subtitle
              font.bold: true
            }

            Text {
              id: updatedText
              textFormat: Text.PlainText
              visible: !root.settingsOpen && (root.refreshedAt !== "" || root.refreshing)
              text: root.refreshing ? "refreshing…" : "Updated " + Model.updatedText(root.refreshedAt, root.nowMs)
              color: root.dimForeground
              font.family: root.contentFontFamily
              font.pixelSize: Style.font.caption

              HoverHandler {
                id: updatedHover
              }

              PanelToolTip {
                visible: updatedHover.hovered && !root.refreshing && Model.clockText(root.refreshedAt) !== ""
                text: "Updated at " + Model.clockText(root.refreshedAt)
                fontFamily: root.contentFontFamily
              }
            }
          }

          Row {
            id: headerActions
            anchors.right: parent.right
            anchors.verticalCenter: parent.verticalCenter
            spacing: Style.space(4)
            PanelActionButton {
              iconText: "󰑐"
              tooltipText: "Refresh now"
              visible: !root.settingsOpen
              foreground: root.contentForeground
              fontFamily: root.contentFontFamily
              focusable: true
              onClicked: if (root.hostWidget && root.hostWidget.refresh) root.hostWidget.refresh()
            }
            PanelActionButton {
              id: backButton
              iconText: root.settingsOpen ? "←" : "󰒓"
              tooltipText: root.settingsOpen ? "Back to usage" : "Settings"
              foreground: root.contentForeground
              fontFamily: root.contentFontFamily
              focusable: true
              onClicked: root.showSettings(!root.settingsOpen)
            }
            PanelActionButton {
              iconText: "×"
              tooltipText: "Close"
              fontSize: Style.font.icon + 3
              size: Math.max(Style.space(22), Style.font.icon + Style.spacing.sm * 2)
              foreground: root.contentForeground
              fontFamily: root.contentFontFamily
              focusable: true
              onClicked: root.close()
            }
          }
        }

        Column {
          width: parent.width

          Row {
            id: tabBar
            readonly property var options: [
              { value: "limits", label: "Limits" },
              { value: "usage", label: "Usage" }
            ]
            readonly property string value: root.tab
            signal changed(string value)

            visible: root.localUsage && !root.settingsOpen
            spacing: Style.space(16)
            onChanged: function (value) {
              root.tab = value
            }

            Repeater {
              model: tabBar.options

              delegate: Item {
                id: tabItem
                required property var modelData
                readonly property bool selected: modelData.value === tabBar.value
                width: tabLabel.implicitWidth
                height: tabLabel.implicitHeight + Style.space(8)
                activeFocusOnTab: true
                Accessible.role: Accessible.PageTab
                Accessible.name: modelData.label
                Keys.onReturnPressed: tabBar.changed(modelData.value)
                Keys.onSpacePressed: tabBar.changed(modelData.value)

                Text {
                  id: tabLabel
                  textFormat: Text.PlainText
                  text: tabItem.modelData.label
                  color: tabItem.selected || tabMouse.containsMouse || tabItem.activeFocus ? root.contentForeground : root.dimForeground
                  font.family: root.contentFontFamily
                  font.pixelSize: Style.font.body
                  font.bold: tabItem.selected
                }

                Rectangle {
                  anchors.bottom: parent.bottom
                  width: parent.width
                  height: 2
                  visible: tabItem.selected
                  color: root.contentForeground
                }

                MouseArea {
                  id: tabMouse
                  anchors.fill: parent
                  hoverEnabled: true
                  cursorShape: Qt.PointingHandCursor
                  onClicked: tabBar.changed(tabItem.modelData.value)
                }
              }
            }
          }

          PanelSeparator {
            width: parent.width
            foreground: root.contentForeground
          }
        }

        Flickable {
          id: scroll
          width: parent.width
          height: Math.max(0, parent.height - y)
          contentWidth: width
          contentHeight: root.settingsOpen ? settingsContent.implicitHeight : content.implicitHeight
          clip: true
          boundsBehavior: Flickable.StopAtBounds

          Loader {
            id: settingsContent
            width: scroll.width
            visible: root.settingsOpen
            active: root.hostWidget !== null
            sourceComponent: Settings {
              hostWidget: root.hostWidget
              foreground: root.contentForeground
              fontFamily: root.contentFontFamily
            }
          }

          Column {
            id: content
            width: scroll.width
            visible: !root.settingsOpen
            spacing: Style.space(16)

            Column {
              id: limitsTab
              width: parent.width
              visible: !root.localUsage || root.tab === "limits"
              spacing: Style.space(16)

              Text {
                textFormat: Text.PlainText
                visible: root.rows.length === 0
                width: parent.width
                text: root.hostWidget && root.hostWidget.enabledProviders.length === 0 ? "No providers enabled" : root.refreshing ? "Loading…" : "No usage data yet"
                color: root.dimForeground
                font.family: root.contentFontFamily
                font.pixelSize: Style.font.body
              }

              Button {
                visible: root.hostWidget && root.hostWidget.enabledProviders.length === 0
                text: "Open settings"
                foreground: root.contentForeground
                fontFamily: root.contentFontFamily
                focusable: true
                onClicked: root.showSettings(true)
              }

              Repeater {
                model: root.rows

                delegate: Column {
                  id: card
                  required property var modelData
                  width: content.width
                  spacing: Style.space(4)

                  Item {
                    width: parent.width
                    height: nameText.implicitHeight

                    Image {
                      id: nameLogo
                      anchors.left: parent.left
                      anchors.verticalCenter: nameText.verticalCenter
                      width: nameText.implicitHeight
                      height: width
                      fillMode: Image.PreserveAspectFit
                      sourceSize: Qt.size(-1, height * 2)
                      source: Qt.resolvedUrl("assets/" + Model.panelLogo(card.modelData.provider))
                    }

                    Text {
                      id: nameText
                      textFormat: Text.PlainText
                      anchors.left: nameLogo.right
                      anchors.leftMargin: Style.space(8)
                      text: card.modelData.name
                      color: root.contentForeground
                      font.family: root.contentFontFamily
                      font.pixelSize: Style.font.subtitle
                      font.bold: true
                    }

                    Text {
                      textFormat: Text.PlainText
                      anchors.right: parent.right
                      anchors.verticalCenter: nameText.verticalCenter
                      text: Model.planText(card.modelData)
                      color: root.dimForeground
                      font.family: root.contentFontFamily
                      font.pixelSize: Style.font.caption
                    }
                  }

                  Text {
                    id: statusLine
                    textFormat: Text.PlainText
                    visible: Model.statusText(card.modelData) !== ""
                    width: parent.width
                    text: Model.statusText(card.modelData)
                    color: root.dimForeground
                    font.family: root.contentFontFamily
                    font.pixelSize: Style.font.caption
                    wrapMode: Text.WordWrap

                    HoverHandler {
                      id: statusHover
                    }

                    PanelToolTip {
                      visible: statusHover.hovered && Model.statusDetail(card.modelData) !== statusLine.text
                      text: Model.statusDetail(card.modelData)
                      fontFamily: root.contentFontFamily
                    }
                  }

                  Text {
                    textFormat: Text.PlainText
                    visible: Model.statusHint(card.modelData) !== ""
                    width: parent.width
                    text: Model.statusHint(card.modelData)
                    color: root.dimForeground
                    font.family: root.contentFontFamily
                    font.pixelSize: Style.font.caption
                    wrapMode: Text.WordWrap
                  }

                  Repeater {
                    model: card.modelData.metrics

                    delegate: Column {
                      id: metric
                      required property var modelData
                      width: card.width
                      spacing: Style.space(4)

                      Item {
                        width: parent.width
                        height: metricLabel.implicitHeight

                        Text {
                          id: metricLabel
                          textFormat: Text.PlainText
                          anchors.left: parent.left
                          text: metric.modelData.label
                          color: root.contentForeground
                          font.family: root.contentFontFamily
                          font.pixelSize: Style.font.caption
                        }

                        Text {
                          textFormat: Text.PlainText
                          anchors.right: parent.right
                          anchors.verticalCenter: metricLabel.verticalCenter
                          text: Model.percentText(metric.modelData.percent) + " used"
                          color: root.hostWidget && root.hostWidget.colorWarnings && Number(metric.modelData.percent) >= root.hostWidget.warningThreshold ? Model.usageColor(metric.modelData.percent) : root.contentForeground
                          font.family: root.contentFontFamily
                          font.pixelSize: Style.font.caption
                        }
                      }

                      Item {
                        id: meter
                        width: parent.width
                        height: Style.space(7)
                        readonly property real gap: Style.space(3)
                        readonly property real fillWidth: Math.round(width * Math.min(1, Math.max(0, Number(metric.modelData.percent || 0) / 100)))
                        readonly property color fillColor: Model.usageColor(metric.modelData.percent)

                        Rectangle {
                          width: meter.fillWidth
                          height: parent.height
                          radius: Style.space(2)
                          gradient: Gradient {
                            orientation: Gradient.Vertical
                            GradientStop { position: 0; color: Qt.lighter(meter.fillColor, 1.12) }
                            GradientStop { position: 1; color: Qt.darker(meter.fillColor, 1.08) }
                          }

                          Behavior on width {
                            NumberAnimation {
                              duration: 250
                              easing.type: Easing.OutCubic
                            }
                          }
                        }

                        Rectangle {
                          x: meter.fillWidth > 0 ? meter.fillWidth + meter.gap : 0
                          width: Math.max(0, meter.width - x)
                          height: parent.height
                          radius: Style.space(2)
                          color: Qt.rgba(root.contentForeground.r, root.contentForeground.g, root.contentForeground.b, 0.12)
                        }

                        Rectangle {
                          readonly property real elapsed: Model.elapsedFraction(metric.modelData, root.nowMs)
                          visible: elapsed >= 0
                          x: Math.min(meter.width - width, Math.max(0, Math.round(meter.width * elapsed) - width / 2))
                          y: -Style.space(2)
                          width: Style.space(2)
                          height: parent.height + Style.space(4)
                          color: "white"
                        }
                      }

                      Text {
                        textFormat: Text.PlainText
                        visible: metric.modelData.resetsAt !== ""
                        text: "resets in " + Model.resetText(metric.modelData.resetsAt, root.nowMs)
                        color: root.dimForeground
                        font.family: root.contentFontFamily
                        font.pixelSize: Style.font.caption
                      }

                      Text {
                        textFormat: Text.PlainText
                        readonly property bool runsOut: Model.projectionRunsOut(metric.modelData, root.nowMs)
                        width: parent.width
                        visible: root.hostWidget && root.hostWidget.showPaceProjection === true && text !== ""
                        text: Model.projectionText(metric.modelData, root.nowMs)
                        color: runsOut && root.hostWidget.colorWarnings ? Model.usageColor(100) : root.dimForeground
                        font.family: root.contentFontFamily
                        font.pixelSize: Style.font.caption
                        wrapMode: Text.WordWrap
                      }
                    }
                  }
                }
              }

              Button {
                visible: Model.anyNeedsSignIn(root.rows)
                text: "Troubleshooting"
                iconText: "↗"
                tooltipText: Model.TROUBLESHOOTING_URL
                foreground: root.contentForeground
                fontFamily: root.contentFontFamily
                focusable: true
                onClicked: Qt.openUrlExternally(Model.TROUBLESHOOTING_URL)
              }
            }

            LocalUsage {
              id: usageView
              width: parent.width
              visible: root.localUsage && root.tab === "usage"
              hostWidget: root.hostWidget
              foreground: root.contentForeground
              fontFamily: root.contentFontFamily
              onOpenSettingsRequested: root.showSettings(true)
            }
          }
        }
      }
    }
  }

  Connections {
    target: keyCatcher.Window.window
    function onActiveFocusItemChanged() {
      var item = keyCatcher.Window.window.activeFocusItem
      if (!root.settingsOpen || !item)
        return
      var ancestor = item
      while (ancestor && ancestor !== settingsContent)
        ancestor = ancestor.parent
      if (!ancestor)
        return
      root.revealItem(item)
    }
  }

  Connections {
    target: usageView.cursorItem
    function onYChanged() { root.revealItem(usageView.cursorItem) }
    function onHeightChanged() { root.revealItem(usageView.cursorItem) }
  }
}
