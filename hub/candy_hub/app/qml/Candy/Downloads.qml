import QtQuick
import QtQuick.Layouts
import QtQuick.Templates as T

Item {
    id: page
    signal settingsWanted()
    readonly property var now: hub.state
    readonly property bool busy: now.current.id !== undefined
    property string list: "queued"
    readonly property var lists: [
        { name: "queued", text: "Waiting", count: now.counts.queued, model: queued },
        { name: "failed", text: "Failed", count: now.counts.failed, model: failed },
        { name: "unsupported", text: "Not a video", count: now.counts.unsupported, model: unsupported },
        { name: "skipped", text: "Skipped", count: now.counts.skipped, model: skipped }
    ]
    readonly property var open: lists.find((one) => one.name === list)

    ColumnLayout {
        anchors { fill: parent; margins: Theme.xl; bottomMargin: 0 }
        spacing: Theme.m
        Text { text: "DOWNLOADS"; Accessible.name: "Downloads"; font: Theme.display(Theme.title); color: Theme.text; Layout.preferredHeight: Theme.control }

        Section {
            title: page.now.paused ? "Paused" : page.busy ? page.now.current.title || "Untitled video" : page.now.waiting.text ? "Waiting" : page.now.counts.queued ? "The next one starts soon" : "Everything is saved"
            note: page.now.paused ? `${page.now.counts.queued} waiting` : page.busy ? `${page.now.counts.done} saved, ${page.now.counts.queued} waiting` : page.now.waiting.text || `${page.now.counts.done} videos in your library`
            bad: !page.now.paused && !page.busy && page.now.waiting.code !== undefined
            Press { visible: page.now.waiting.code === "hold"; text: "Try now"; onClicked: hub.setPaused(false) }
            Press { visible: !page.now.paused && page.now.waiting.code === "no-ffmpeg"; text: "Open Settings"; onClicked: page.settingsWanted() }
            Press {
                visible: page.now.paused || page.busy || page.now.counts.queued > 0
                main: page.now.paused
                glyph: page.now.paused ? "\ue768" : "\ue769"
                text: page.now.paused ? "Resume" : "Pause"
                onClicked: hub.setPaused(!page.now.paused)
            }
            below: Meter {
                Layout.fillWidth: true
                visible: page.busy
                share: page.now.current.percent === undefined || page.now.current.percent === null ? -1 : page.now.current.percent / 100
            }
        }
        Section {
            id: facebook
            readonly property bool here: page.now.clients.some((one) => one.here)
            readonly property bool running: here && /^(Import (starting|running|paused)|Reading|Looking for|Saving pictures: )/.test(page.now.report.text || "")
            title: page.now.report.text ? `Facebook Saved, ${Theme.when(page.now.report.at)}` : "Facebook Saved"
            note: !page.now.clients.length ? "Install the browser extension first, under Settings." : [page.now.report.text || "Not checked yet.", here ? "" : "Open your browser to check again."].filter(Boolean).join("\n")
            bad: page.now.report.kind === "problem"
            Press { visible: page.now.clients.length > 0 && !facebook.running; enabled: facebook.here && !instagram.running; text: "Check now"; onClicked: hub.tellBrowser("check") }
            Press { visible: page.now.clients.length > 0 && !facebook.running; enabled: facebook.here && !instagram.running; text: "Import everything"; onClicked: hub.tellBrowser("import") }
            Press { visible: facebook.running; text: "Stop"; onClicked: hub.tellBrowser("stop") }
        }
        Section {
            id: instagram
            readonly property var report: page.now.instagram_report
            readonly property bool running: facebook.here && /^(Import (starting|running|paused)|Reading|Saving posts: )/.test(report.text || "")
            visible: page.now.clients.length > 0
            title: report.text ? `Instagram Saved, ${Theme.when(report.at)}` : "Instagram Saved"
            note: report.text || "Not checked yet. It is only read when you press a button."
            bad: report.kind === "problem"
            Press { visible: !instagram.running; enabled: facebook.here && !facebook.running; text: "Check now"; onClicked: hub.tellBrowser("check", "instagram") }
            Press { visible: !instagram.running; enabled: facebook.here && !facebook.running; text: "Import everything"; onClicked: hub.tellBrowser("import", "instagram") }
            Press { visible: !instagram.running && page.now.instagram_posts > 0; enabled: facebook.here && !facebook.running; text: `Save posts (${page.now.instagram_posts})`; onClicked: hub.tellBrowser("pictures", "instagram") }
            Press { visible: instagram.running; text: "Stop"; onClicked: hub.tellBrowser("stop") }
        }

        RowLayout {
            Layout.topMargin: Theme.s
            spacing: Theme.s
            Repeater {
                model: page.lists.length
                T.AbstractButton {
                    id: tab
                    visible: one.name !== "skipped" || one.count > 0 || checked
                    required property int index
                    readonly property var one: page.lists[index]
                    checked: page.list === one.name
                    hoverEnabled: true
                    focusPolicy: Qt.TabFocus
                    implicitHeight: Theme.control
                    implicitWidth: words.implicitWidth + 2 * Theme.l
                    Accessible.role: Accessible.PageTab
                    Accessible.name: `${one.text}, ${one.count}`
                    onClicked: page.list = one.name
                    contentItem: Item {
                        Row {
                            id: words
                            anchors.centerIn: parent
                            spacing: Theme.s
                            Label { id: tabName; text: tab.one.text; strong: tab.checked; wrapMode: Text.NoWrap }
                            Text { anchors.baseline: tabName.baseline; text: tab.one.count; font.family: Theme.head; font.pixelSize: Theme.normal; color: tab.one.name === "failed" && tab.one.count ? Theme.bad : Theme.soft }
                        }
                    }
                    background: Rectangle {
                        radius: Theme.round
                        color: tab.hovered ? Theme.hover : "transparent"
                        border.width: tab.visualFocus ? 2 : 0; border.color: Theme.mainLine
                        Rectangle { visible: tab.checked; anchors.bottom: parent.bottom; width: parent.width; height: 3; color: Theme.text }
                    }
                    HoverHandler { cursorShape: Qt.PointingHandCursor }
                }
            }
            Item { Layout.fillWidth: true }
            Press { visible: page.list === "failed" && page.now.counts.failed > 0; text: "Try all again"; onClicked: hub.retryAll() }
            Press { visible: page.list === "failed" && page.now.counts.failed > 0; text: "Remove all"; onClicked: hub.skipFailed() }
            Press { visible: (page.list === "unsupported" && page.now.counts.unsupported > 0 || page.list === "failed" && page.now.stale_posts > 0) && !facebook.running; enabled: facebook.here && !instagram.running; main: true; text: "Save pictures"; onClicked: hub.tellBrowser("pictures") }
        }
        Rectangle { Layout.fillWidth: true; Layout.alignment: Qt.AlignTop; Layout.topMargin: -Theme.m - 1; implicitHeight: 1; color: Theme.line }
        Label {
            visible: page.list === "unsupported" && page.now.counts.unsupported > 0
            Layout.fillWidth: true
            text: facebook.here ? "Posts and links you saved. Save pictures opens the Facebook posts one by one in your browser and saves their pictures as JPG. It takes its time, so Facebook is not bothered. Posts from Instagram have their own button above."
                : "Posts and links you saved. Open your browser with the extension to save the pictures of Facebook posts."
            soft: true
        }
        ListView {
            id: rows
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            model: page.open.model
            T.ScrollBar.vertical: Scroll { x: rows.width - width }
            leftMargin: Theme.s; rightMargin: Theme.xl
            delegate: DownloadRow { width: rows.width - rows.leftMargin - rows.rightMargin; list: page.list; onMenuWanted: { menu.line = { itemId, link }; menu.popup() } }
            Label {
                anchors { top: parent.top; left: parent.left; topMargin: Theme.m }
                visible: rows.count === 0 && page.open.model.loaded
                soft: true
                text: ({ queued: "Nothing is waiting.", failed: "Nothing failed.", unsupported: "Nothing here.", skipped: "Nothing is skipped." })[page.list]
            }
        }
    }
    CandyMenu {
        id: menu
        property var line: ({})
        Choice { glyph: "\ue72c"; text: "Try again"; visible: page.list === "failed"; onTriggered: hub.retry(menu.line.itemId) }
        Choice { glyph: "\ue7a7"; text: "Bring back"; visible: page.list === "skipped"; onTriggered: hub.bringBack(menu.line.itemId) }
        Choice { glyph: "\ue774"; text: "Open the original"; onTriggered: hub.openLink(menu.line.link) }
        Choice { glyph: "\ue8c8"; text: "Copy link"; onTriggered: hub.copyLink(menu.line.link) }
        Choice { glyph: "\ue74d"; text: page.list === "queued" ? "Skip this one" : "Remove from the list"; visible: page.list !== "skipped"; onTriggered: hub.skip(menu.line.itemId) }
    }
}
