import QtQuick
import QtQuick.Layouts
import QtQuick.Templates as T

Item {
    id: library
    property string kind: ""         // videos, pictures or both
    property string site: ""         // all videos of one site
    property int listId: 0             // one of the user's lists
    readonly property var listed: Array.from(lists.all).find((one) => one.id === listId)
    property var picked: []          // only these, chosen by an agent
    property string heading: ""      // above what was picked
    property real tile: 200          // wanted width of a picture
    property string sort: "newest"
    property bool quiet: false       // something is in front of it
    readonly property bool atTop: grid.contentY <= grid.originY + 40
    readonly property var group: Array.from(hub.groups).find((one) => one.site === site)
    signal opened(int itemId)
    signal needsFolder()
    signal everythingWanted()

    readonly property var orders: [
        ["newest", "Newest saved"], ["oldest", "Oldest saved"], ["longest", "Longest first"],
        ["shortest", "Shortest first"], ["title", "By title"], ["creator", "By creator"]
    ]
    function ask() { videos.show(words.text, kind, sort, site, picked, listId) }
    function pick(ids, name) {
        heading = name
        if (!ids.length && !picked.length) return
        picked = ids
        words.clear(); ask(); grid.positionViewAtBeginning()
    }
    function search(text) { words.text = text }
    function focusSearch() { words.forceActiveFocus(); words.selectAll() }
    function focusGrid() { grid.forceActiveFocus() }
    function reveal(itemId) {
        const n = videos.indexOf(itemId)
        if (n >= 0) { grid.currentIndex = n; grid.positionViewAtIndex(n, GridView.Contain) }
        focusGrid()
    }
    onKindChanged: { words.clear(); ask(); grid.positionViewAtBeginning() }
    onSiteChanged: { words.clear(); ask(); grid.positionViewAtBeginning() }
    onListIdChanged: { known = isThere(); words.clear(); ask(); grid.positionViewAtBeginning() }
    property bool known: false       // the list in sight was in the sidebar: one that an agent just made comes a moment later
    function isThere() { return Array.from(lists.all).some((one) => one.id === listId) }
    Connections {
        target: lists
        function onChanged() {
            const there = library.isThere()
            if (library.listId && library.known && !there) Qt.callLater(library.everythingWanted)   // it was deleted
            library.known = there
        }
    }
    onSortChanged: { ask(); grid.positionViewAtBeginning() }
    Component.onCompleted: ask()

    RowLayout {
        id: header
        anchors { left: parent.left; right: parent.right; top: parent.top; margins: Theme.xl; bottomMargin: 0 }
        height: Theme.control
        spacing: Theme.m
        Text {
            readonly property string shown: library.picked.length ? library.heading || "Picked for you" : library.listId ? library.listed?.name ?? "" : library.kind === "videos" ? "Videos / Reels" : library.kind === "pictures" ? "Pictures" : library.site ? library.group?.name ?? library.site : "Everything"
            text: Theme.caps(shown); Accessible.name: shown
            textFormat: Text.PlainText
            font: Theme.display(library.width < 700 ? Theme.large : Theme.title); color: Theme.text
            elide: Text.ElideRight; Layout.fillWidth: true; Layout.minimumWidth: 0; Layout.maximumWidth: Math.ceil(implicitWidth)   // gives way before the controls do
        }
        Text {
            text: videos.count; visible: videos.loaded
            font: Theme.display(library.width < 700 ? Theme.large : Theme.title); color: Theme.soft
        }
        Press { visible: library.picked.length > 0 && library.width > 840; glyph: "\ue711"; text: "Show everything"; onClicked: library.everythingWanted() }
        IconButton { visible: library.picked.length > 0 && library.width <= 840; glyph: "\ue711"; text: "Show everything"; onClicked: library.everythingWanted() }
        Item { Layout.fillWidth: true }
        SearchField {
            id: words
            Layout.preferredWidth: Math.min(280, library.width * 0.28) - (library.picked.length && library.width <= 840 ? 40 : 0)
            placeholderText: "Search title or creator"
            onTextChanged: typing.restart()
            Keys.onDownPressed: library.focusGrid()
            Keys.onReturnPressed: library.focusGrid()
            Timer { id: typing; interval: 180; onTriggered: { library.ask(); grid.positionViewAtBeginning() } }
        }
        Press {
            glyph: "\ue8cb"
            text: library.orders.find((one) => one[0] === library.sort)?.[1] ?? library.orders[0][1]
            onClicked: orderMenu.open()
            CandyMenu {
                id: orderMenu
                y: parent.height + Theme.xs
                x: parent.width - width
                Repeater {
                    model: library.orders
                    Choice {
                        required property var modelData
                        text: modelData[1]; checkable: true; checked: library.sort === modelData[0]
                        onTriggered: library.sort = modelData[0]
                    }
                }
            }
        }
        component Picture: Text { text: "\ue91b"; font.family: Theme.icons; color: Theme.soft }
        Picture { font.pixelSize: 13; visible: sizer.visible }
        Range {
            id: sizer
            implicitWidth: 96
            knob: true
            visible: library.width > (library.picked.length ? 1000 : 900)
            from: 140; to: 340
            Accessible.name: "Picture size"
            onMoved: library.tile = value
            Binding { target: sizer; property: "value"; value: library.tile; when: !sizer.pressed }
            Tip { visible: sizer.hovered && !sizer.pressed; text: "Picture size (Ctrl + mouse wheel)" }
        }
        Picture { font.pixelSize: 20; visible: sizer.visible }
    }

    GridView {
        id: grid
        anchors { left: parent.left; right: parent.right; top: header.bottom; bottom: parent.bottom; topMargin: Theme.l; leftMargin: Theme.xl - Theme.gap / 2; rightMargin: Theme.s }
        readonly property int across: Math.max(1, Math.round((width - 16) / library.tile))
        cellWidth: Math.floor((width - 16) / across)
        cellHeight: Math.round((cellWidth - Theme.gap) * 1.6) + Theme.gap
        clip: true
        model: videos
        focus: true
        keyNavigationEnabled: true
        activeFocusOnTab: true
        currentIndex: 0
        boundsBehavior: Flickable.StopAtBounds
        cacheBuffer: 800
        T.ScrollBar.vertical: Scroll {}
        delegate: Tile {
            width: grid.cellWidth; height: grid.cellHeight
            current: GridView.isCurrentItem && grid.activeFocus && grid.byKeys
            still: library.quiet || grid.moving || deleting.visible   // a preview would hold on to the file
            onOpened: { grid.currentIndex = index; library.opened(itemId) }
            onMenuWanted: { menu.video = videos.at(index); menu.popup() }
        }
        property bool byKeys: false
        onCountChanged: if (count > 0 && currentIndex >= count) currentIndex = count - 1   // the last one was deleted
        Keys.onPressed: (event) => {
            byKeys = true
            if ([Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space].includes(event.key) && currentIndex >= 0) {
                if (!event.isAutoRepeat && !justDeleted.running) library.opened(videos.at(currentIndex).itemId)
                event.accepted = true
            } else if (event.key === Qt.Key_Delete && currentIndex >= 0) { deleting.ask(videos.at(currentIndex)); event.accepted = true }
            else if (event.key === Qt.Key_Home) { currentIndex = 0; positionViewAtBeginning(); event.accepted = true }
            else if (event.key === Qt.Key_End) { currentIndex = count - 1; positionViewAtEnd(); event.accepted = true }
            else if (event.key === Qt.Key_PageDown) { currentIndex = Math.min(count - 1, currentIndex + across * 2); event.accepted = true }
            else if (event.key === Qt.Key_PageUp) { currentIndex = Math.max(0, currentIndex - across * 2); event.accepted = true }
        }
        WheelHandler {
            acceptedModifiers: Qt.ControlModifier
            onWheel: (event) => library.tile = Math.min(340, Math.max(140, library.tile + (event.angleDelta.y > 0 ? 20 : -20)))
        }
        PointHandler { onActiveChanged: grid.byKeys = false }
    }
    VideoMenu { id: menu; listId: library.listId; onPlay: library.opened(video.itemId); onRemove: deleting.ask(video) }
    DeleteBox { id: deleting; onAgreed: (itemId) => { justDeleted.restart(); videos.leave(itemId); hub.deleteItem(itemId) } }
    Timer { id: justDeleted; interval: 500 }   // a second Enter is not meant for the next video
    Connections { target: hub; function onDeleteEnded(itemId, gone) { videos.left(itemId, gone) } }

    Press {
        anchors { horizontalCenter: grid.horizontalCenter; top: grid.top; topMargin: Theme.s }
        visible: videos.newer > 0
        main: true; glyph: "\ue74a"
        text: videos.newer === 1 ? "1 new video" : `${videos.newer} new videos`
        onClicked: { videos.showNewer(); grid.positionViewAtBeginning() }
    }
    Empty {
        visible: videos.loaded && videos.count === 0 && !hub.state.archive
        glyph: "\ue8b7"; title: "Where should your videos go?"
        advice: "Choose a folder with enough space. Nothing is downloaded before that."
        action: "Choose a folder"; onActed: library.needsFolder()
    }
    Empty {
        visible: videos.loaded && videos.count === 0 && hub.state.archive !== "" && words.text === "" && !library.listId
        glyph: "\ue714"; title: "Nothing here yet"
        advice: "Open a page with a video and press Snatch in the browser extension, or save a video on Facebook. It shows up here."
    }
    Empty {
        visible: videos.loaded && videos.count === 0 && library.listId > 0 && words.text === ""
        glyph: "\ue8fd"; title: "This list is empty"
        advice: "Right click a video or picture and choose Add to a list, or ask for it in the chat."
        action: "Show everything"; onActed: library.everythingWanted()
    }
    Empty {
        visible: videos.loaded && videos.count === 0 && words.text !== ""
        glyph: "\ue721"; title: `Nothing found for “${words.text}”`
        advice: "Try fewer letters, or look under Everything."
        action: "Clear the search"; onActed: words.clear()
    }
}
