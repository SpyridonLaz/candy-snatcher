import QtQuick
import QtQuick.Layouts
import QtQuick.Templates as T

Item {
    id: library
    property int collection: 0
    property string site: ""         // all videos of one site
    property real tile: 200          // wanted width of a picture
    property string sort: "newest"
    property bool quiet: false       // something is in front of it
    readonly property bool atTop: grid.contentY <= grid.originY + 40
    readonly property var chosen: (hub.state.collections || []).find((one) => one.id === collection)
    readonly property var group: Array.from(hub.groups).find((one) => one.site === site)
    signal opened(int itemId)
    signal needsFolder()

    readonly property var orders: [
        ["newest", "Newest saved"], ["oldest", "Oldest saved"], ["longest", "Longest first"],
        ["shortest", "Shortest first"], ["title", "By title"], ["creator", "By creator"]
    ]
    function ask() { videos.show(search.text, collection, sort, site) }
    function focusSearch() { search.forceActiveFocus(); search.selectAll() }
    function focusGrid() { grid.forceActiveFocus() }
    function reveal(itemId) {
        const n = videos.indexOf(itemId)
        if (n >= 0) { grid.currentIndex = n; grid.positionViewAtIndex(n, GridView.Contain) }
        focusGrid()
    }
    onCollectionChanged: { search.clear(); ask(); grid.positionViewAtBeginning() }
    onSiteChanged: { search.clear(); ask(); grid.positionViewAtBeginning() }
    onSortChanged: { ask(); grid.positionViewAtBeginning() }
    Component.onCompleted: ask()

    RowLayout {
        id: header
        anchors { left: parent.left; right: parent.right; top: parent.top; margins: Theme.xl; bottomMargin: 0 }
        height: Theme.control
        spacing: Theme.m
        Rectangle { visible: library.collection > 0; width: 20; height: 20; radius: 7; color: Theme.candy(library.collection || 1) }
        Text {
            text: library.collection ? library.chosen?.name ?? "" : library.site ? library.group?.name ?? library.site : "Everything"
            textFormat: Text.PlainText
            font.family: Theme.head; font.pixelSize: Theme.title; color: Theme.text
            elide: Text.ElideRight; Layout.maximumWidth: Math.max(100, library.width - (sizer.visible ? 700 : 480))
        }
        Text {
            text: videos.count; visible: videos.loaded
            font.family: Theme.head; font.pixelSize: Theme.title; color: Theme.soft
        }
        Item { Layout.fillWidth: true }
        SearchField {
            id: search
            Layout.preferredWidth: Math.min(280, library.width * 0.28)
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
            visible: library.width > 840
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
        anchors { left: parent.left; right: parent.right; top: header.bottom; bottom: parent.bottom; topMargin: Theme.l; leftMargin: Theme.xl - 5; rightMargin: Theme.s }
        readonly property int across: Math.max(1, Math.round((width - 16) / library.tile))
        cellWidth: Math.floor((width - 16) / across)
        cellHeight: Math.round((cellWidth - 10) * 1.6) + 10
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
            still: library.quiet || grid.moving
            onOpened: { grid.currentIndex = index; library.opened(itemId) }
            onMenuWanted: { menu.video = videos.at(index); menu.popup() }
        }
        property bool byKeys: false
        Keys.onPressed: (event) => {
            byKeys = true
            if ([Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space].includes(event.key) && currentIndex >= 0) {
                library.opened(videos.at(currentIndex).itemId); event.accepted = true
            } else if (event.key === Qt.Key_Home) { currentIndex = 0; positionViewAtBeginning(); event.accepted = true }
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
    VideoMenu { id: menu; onPlay: library.opened(video.itemId) }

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
        visible: videos.loaded && videos.count === 0 && hub.state.archive !== "" && search.text === ""
        glyph: "\ue714"; title: "Nothing here yet"
        advice: "Open a page with a video and press Snatch in the browser extension, or save a video on Facebook. It shows up here."
    }
    Empty {
        visible: videos.loaded && videos.count === 0 && search.text !== ""
        glyph: "\ue721"; title: `Nothing found for “${search.text}”`
        advice: "Try fewer letters, or another collection."
        action: "Clear the search"; onActed: search.clear()
    }
}
