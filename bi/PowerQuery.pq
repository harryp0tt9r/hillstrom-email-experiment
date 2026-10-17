// Use in the Power Query Advanced Editor. Change the connection for your database.
let
    Server = "localhost:55432",
    Database = "aviation",
    Source = PostgreSQL.Database(Server, Database, [CreateNavigationProperties = false]),
    RouteDay = Source{[Schema = "aviation", Item = "bi_route_day"]}[Data],
    Typed = Table.TransformColumnTypes(RouteDay, {
        {"flight_date", type date}, {"month", type date}, {"scheduled", Int64.Type},
        {"on_time", Int64.Type}, {"late", Int64.Type}, {"cancelled", Int64.Type}, {"diverted", Int64.Type}
    })
in
    Typed
