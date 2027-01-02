import QtQuick
import QtQuick.Layouts
import QtQuick.Templates as T

Rectangle {
    id: sidebar
    property string place
    property string kind             // videos, pictures or both ("")
    property string site             // all videos of one site; "": not chosen
    property string folded: "[]"     // the sites whose videos and pictures are folded away, as JSON
    property bool talking: false     // the chat is open
    signal chosen(string where, string which, string site)
    signal chatWanted()
    readonly property var rows: {
        const all = []
        for (const one of hub.groups) {
            all.push(Object.assign({ group: true }, one))
            if (isFolded(one.site)) continue
            if (one.videos) all.push({ group: false, site: one.site, kind: "videos", glyph: "\ue714", name: "Videos / Reels", count: one.videos })
            if (one.pictures) all.push({ group: false, site: one.site, kind: "pictures", glyph: "\ue91b", name: "Pictures", count: one.pictures })
        }
        return all
    }
    function isFolded(which) { return JSON.parse(folded || "[]").includes(which) }
    function fold(which, wanted) {
        folded = JSON.stringify([...JSON.parse(folded || "[]").filter((one) => one !== which), ...(wanted ? [which] : [])])
    }
    readonly property var counts: hub.state.counts
    color: Theme.side
    Rectangle { anchors { right: parent.right; top: parent.top; bottom: parent.bottom } width: 1; color: Theme.line }

    ColumnLayout {
        anchors { fill: parent; margins: Theme.m }
        spacing: 0

        Row {
            spacing: Theme.s
            Layout.margins: Theme.s
            Layout.bottomMargin: Theme.l
            Image { source: "candy.svg"; sourceSize: Qt.size(60, 60); width: 30; height: 30; anchors.verticalCenter: parent.verticalCenter }
            Text { text: "CANDY SNATCHER"; Accessible.name: "Candy Snatcher"; font: Theme.display(Theme.large); color: Theme.text; anchors.verticalCenter: parent.verticalCenter }
        }
        NavItem {
            Layout.fillWidth: true
            glyph: "\ue80f"; text: "Everything"; count: sidebar.counts.done
            checked: sidebar.place === "library" && sidebar.kind === "" && sidebar.site === ""
            onClicked: sidebar.chosen("library", "", "")
        }
        ListView {
            id: list
            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.topMargin: Theme.m
            clip: true
            spacing: 0
            boundsBehavior: Flickable.StopAtBounds
            T.ScrollBar.vertical: Scroll { id: bar }
            model: sidebar.rows
            // The list is made anew when a count changes: stay where the user was.
            property real kept: 0
            onContentYChanged: if (moving || bar.pressed) kept = contentY
            onModelChanged: contentY = Math.max(0, Math.min(kept, contentHeight - height))
            delegate: NavItem {
                required property var modelData
                width: list.width
                group: modelData.group
                folds: group
                folded: folds && sidebar.isFolded(modelData.site)
                inset: group ? 0 : Theme.l
                editable: group
                glyph: modelData.glyph ?? ""
                text: modelData.name; count: modelData.count
                checked: sidebar.place === "library" && sidebar.site === modelData.site && sidebar.kind === (modelData.kind ?? "")
                onClicked: sidebar.chosen("library", modelData.kind ?? "", modelData.site)
                onFoldWanted: (wanted) => sidebar.fold(modelData.site, wanted)
                onRenameWanted: {
                    renaming.target = modelData
                    const spot = mapToItem(sidebar, 0, height)
                    renaming.x = Theme.m; renaming.y = spot.y
                    renaming.ask(modelData)
                }
            }
        }
        NowSaving {
            Layout.fillWidth: true
            Layout.bottomMargin: Theme.s
            onOpened: sidebar.chosen("downloads", "", "")
        }
        NavItem {
            visible: chat.state.offered
            Layout.fillWidth: true
            glyph: "\ue8bd"; text: "Ask Claude"
            checked: sidebar.talking
            onClicked: sidebar.chatWanted()
            Tip { visible: parent.hovered; text: "Ask Claude (Ctrl+J)" }
        }
        NavItem {
            Layout.fillWidth: true
            glyph: "\ue896"; text: "Downloads"
            count: sidebar.counts.failed || sidebar.counts.queued + sidebar.counts.downloading
            alert: sidebar.counts.failed > 0
            checked: sidebar.place === "downloads"
            onClicked: sidebar.chosen("downloads", "", "")
        }
        NavItem {
            Layout.fillWidth: true
            glyph: "\ue713"; text: "Settings"
            checked: sidebar.place === "settings"
            onClicked: sidebar.chosen("settings", "", "")
        }
    }
    RenameBox {
        id: renaming
        property var target: ({})
        onNamed: (name) => hub.nameSite(target.site, name)
    }
}
