"""The server on the user's own computer. It runs workflows for the editor and shows their results.

guard.py decides who may use it, app.py has the routes, service.py does the work, and start.py is `nodoscope edit`. The
server never imports a node and never opens an image: workers and the view process do that. See
documentation/spec/http.md.
"""
