import QtQuick
import QtQuick.Layouts
import QtQuick.Templates as T

Rectangle {
    id: sidebar
    property string place
    property string kind             // videos, pictures or both ("")
    property string site             // all videos of one site; "": not chosen
    property int listId              // one of the user's lists; 0: not chosen
    property string folded: "[]"     // the sites whose videos and pictures are folded away, as JSON
    property bool talking: false     // the chat is open
    signal chosen(string where, string which, string site, int list)
    signal chatWanted()
    readonly property var rows: {
        const all = []
        for (const one of hub.groups) {
            all.push(Object.assign({ group: true }, one))
            if (isFolded(one.site)) continue
            if (one.videos) all.push({ group: false, site: one.site, kind: "videos", glyph: "\ue714", name: "Videos / Reels", count: one.videos })
            if (one.pictures) all.push({ group: false, site: one.site, kind: "pictures", glyph: "\ue91b", name: "Pictures", count: one.pictures })
        }
        all.push({ group: true, own: true, site: "own lists", name: "Your lists", count: -1 })
        if (!isFolded("own lists")) for (const one of lists.all) all.push({ group: false, list: one.id, glyph: "\ue8fd", name: one.name, count: one.count })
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
            checked: sidebar.place === "library" && sidebar.kind === "" && sidebar.site === "" && !sidebar.listId
            onClicked: sidebar.chosen("library", "", "", 0)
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
                editable: group && !modelData.own || Boolean(modelData.list)
                addable: modelData.own ?? false
                glyph: modelData.glyph ?? ""
                text: modelData.name; count: modelData.count
                checked: sidebar.place === "library" && !modelData.own && (modelData.list ? sidebar.listId === modelData.list : !sidebar.listId && sidebar.site === modelData.site && sidebar.kind === (modelData.kind ?? ""))
                onClicked: modelData.own ? sidebar.fold(modelData.site, !folded) : sidebar.chosen("library", modelData.kind ?? "", modelData.site ?? "", modelData.list ?? 0)
                onAddWanted: ask({ isNew: true }, { title: "New list", name: "", longest: lists.longest })
                onFoldWanted: (wanted) => sidebar.fold(modelData.site, wanted)
                onRenameWanted: ask(modelData, modelData.list ? { name: modelData.name, longest: lists.longest, removable: true } : modelData)
                function ask(target, about) {
                    renaming.target = target
                    const spot = mapToItem(sidebar, 0, height)
                    renaming.x = Theme.m; renaming.y = spot.y
                    renaming.ask(about)
                }
            }
        }
        NowSaving {
            Layout.fillWidth: true
            Layout.bottomMargin: Theme.s
            onOpened: sidebar.chosen("downloads", "", "", 0)
        }
        NavItem {
            visible: chat.state.offered
            Layout.fillWidth: true
            glyph: "\ue8bd"; text: `Ask ${chat.state.name}`
            checked: sidebar.talking
            onClicked: sidebar.chatWanted()
            Tip { visible: parent.hovered; text: `Ask ${chat.state.name} (Ctrl+J)` }
        }
        NavItem {
            Layout.fillWidth: true
            glyph: "\ue896"; text: "Downloads"
            count: sidebar.counts.failed || sidebar.counts.queued + sidebar.counts.downloading
            alert: sidebar.counts.failed > 0
            checked: sidebar.place === "downloads"
            onClicked: sidebar.chosen("downloads", "", "", 0)
        }
        NavItem {
            Layout.fillWidth: true
            glyph: "\ue713"; text: "Settings"
            checked: sidebar.place === "settings"
            onClicked: sidebar.chosen("settings", "", "", 0)
        }
    }
    RenameBox {
        id: renaming
        property var target: ({})
        onNamed: (name) => {
            if (target.isNew) { if (name.trim()) lists.make(name) }
            else if (target.list) { if (name.trim() && name !== target.name) lists.rename(target.list, name) }
            else hub.nameSite(target.site, name)
        }
        onRemoved: lists.remove(target.list)
    }
}
