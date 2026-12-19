$(document).ready(function () {
    // CRUD tables: default search + paging ON
    $('.crud-table').DataTable();

    // Filter/Search module: default search MUST be OFF
    $('#searchTable').DataTable({
        searching: false,
        paging: true
    });
});

function confirmDelete(label) {
    return confirm('Delete ' + label + '? This cannot be undone.');
}
