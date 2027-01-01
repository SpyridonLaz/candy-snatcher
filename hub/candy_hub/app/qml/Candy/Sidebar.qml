import QtQuick
import QtQuick.Layouts
import QtQuick.Templates as T

Rectangle {
    id: sidebar
    property string place
    property int collection
    property string site             // all videos of one site; "": not chosen
    property string folded: "[]"     // the sites whose collections are folded away, as JSON
    signal chosen(string where, int which, string site)
    readonly property var rows: {
        const all = []
        for (const one of hub.groups) {
            all.push(Object.assign({ group: true }, one))
            if (!isFolded(one.site)) for (const each of one.collections) all.push(Object.assign({ group: false }, each))
        }
        return all
    }
    function isFolded(which) { return JSON.parse(folded || "[]").includes(which) }
    function fold(which, wanted) {
        folded = JSON.stringify([...JSON.parse(folded || "[]").filter((one) => one !== which), ...(wanted ? [which] : [])])
    }
    readonly property var counts: hub.state.counts
    color: Theme.side

    ColumnLayout {
        anchors { fill: parent; margins: Theme.m }
        spacing: 2

        Row {
            spacing: Theme.s
            Layout.margins: Theme.s
            Layout.bottomMargin: Theme.l
            Image { source: "candy.svg"; sourceSize: Qt.size(60, 60); width: 30; height: 30; anchors.verticalCenter: parent.verticalCenter }
            Text { text: "Candy Snatcher"; font.family: Theme.head; font.pixelSize: 19; color: Theme.text; anchors.verticalCenter: parent.verticalCenter }
        }
        NavItem {
            Layout.fillWidth: true
            glyph: "\ue714"; text: "Everything"; count: sidebar.counts.done
            checked: sidebar.place === "library" && sidebar.collection === 0 && sidebar.site === ""
            onClicked: sidebar.chosen("library", 0, "")
        }
        ListView {
            id: list
            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.topMargin: Theme.m
            clip: true
            spacing: 2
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
                folds: group && modelData.collections.length > 0
                folded: folds && sidebar.isFolded(modelData.site)
                inset: group ? 0 : Theme.l
                editable: true
                candy: group ? "transparent" : Theme.candy(modelData.id)
                text: modelData.name; count: modelData.count
                checked: sidebar.place === "library" && (group ? sidebar.site === modelData.site : sidebar.collection === modelData.id)
                onClicked: group ? sidebar.chosen("library", 0, modelData.site) : sidebar.chosen("library", modelData.id, "")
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
            onOpened: sidebar.chosen("downloads", 0, "")
        }
        NavItem {
            Layout.fillWidth: true
            glyph: "\ue896"; text: "Downloads"
            count: sidebar.counts.failed || sidebar.counts.queued + sidebar.counts.downloading
            alert: sidebar.counts.failed > 0
            checked: sidebar.place === "downloads"
            onClicked: sidebar.chosen("downloads", 0, "")
        }
        NavItem {
            Layout.fillWidth: true
            glyph: "\ue713"; text: "Settings"
            checked: sidebar.place === "settings"
            onClicked: sidebar.chosen("settings", 0, "")
        }
    }
    RenameBox {
        id: renaming
        property var target: ({})
        onNamed: (name) => target.group ? hub.nameSite(target.site, name) : hub.nameCollection(target.id, name)
    }
}
