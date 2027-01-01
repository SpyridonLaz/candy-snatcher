import QtQuick

// Who posted the video. A click opens their page.
Label {
    id: creator
    property int itemId
    property bool active: true
    visible: text !== ""
    maximumLineCount: 1
    elide: Text.ElideRight
    font.underline: over.hovered
    Accessible.role: Accessible.Link
    Accessible.name: `Open the page of ${text}`
    Accessible.onPressAction: hub.openCreator(itemId)
    Item {   // only the words, not the empty space after them
        width: Math.min(creator.width, creator.contentWidth); height: creator.height
        HoverHandler { id: over; enabled: creator.active; cursorShape: Qt.PointingHandCursor }
        TapHandler { enabled: creator.active; gesturePolicy: TapHandler.WithinBounds; onTapped: hub.openCreator(creator.itemId) }
    }
}
