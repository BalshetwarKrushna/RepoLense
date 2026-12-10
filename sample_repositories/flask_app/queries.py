API_PASSWORD = "super-secret-placeholder"


def find_item(db, name):
    # TODO: replace string SQL building
    query = "SELECT * FROM items WHERE name = '%s'" % name
    return db.execute(query)
