import math
import time
from typing import Any

import folium
import pandas as pd
import requests
import streamlit as st
from folium.plugins import MarkerCluster
from streamlit_folium import st_folium

st.set_page_config(page_title="InPost Glasgow APM Network", page_icon="📦", layout="wide")

# Approximate Glasgow study boundary: west, south, east, north.
GLASGOW_BBOX = (-4.45, 55.78, -4.05, 55.95)
OVERPASS_URLS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
]
OSRM_URL = "https://router.project-osrm.org"
USER_AGENT = "InPostGlasgowNetworkStudy/1.0 (Streamlit portfolio project)"


def overpass_query() -> str:
    west, south, east, north = GLASGOW_BBOX
    bbox = f"{south},{west},{north},{east}"
    # Search parcel-locker objects only. Filtering to InPost below excludes
    # staffed parcel shops and lockers belonging to other operators.
    return f"""
    [out:json][timeout:60];
    (
      node["amenity"="parcel_locker"]({bbox});
      way["amenity"="parcel_locker"]({bbox});
      relation["amenity"="parcel_locker"]({bbox});
    );
    out center tags;
    """


@st.cache_data(ttl=3600, show_spinner=False)
def fetch_inpost_apms() -> pd.DataFrame:
    query = overpass_query()
    headers = {"User-Agent": USER_AGENT}
    last_error = None

    for endpoint in OVERPASS_URLS:
        try:
            response = requests.post(
                endpoint, data={"data": query}, headers=headers, timeout=90
            )
            response.raise_for_status()
            payload = response.json()
            rows = []

            for element in payload.get("elements", []):
                tags = element.get("tags", {})
                identity = " ".join(
                    str(tags.get(k, ""))
                    for k in ("brand", "operator", "name", "brand:wikidata")
                ).lower()
                if "inpost" not in identity:
                    continue

                if element.get("type") == "node":
                    lat, lon = element.get("lat"), element.get("lon")
                else:
                    centre = element.get("center", {})
                    lat, lon = centre.get("lat"), centre.get("lon")

                if lat is None or lon is None:
                    continue

                address_parts = [
                    tags.get("addr:housenumber", ""),
                    tags.get("addr:street", ""),
                    tags.get("addr:suburb", ""),
                    tags.get("addr:city", ""),
                    tags.get("addr:postcode", ""),
                ]
                address = ", ".join(str(x).strip() for x in address_parts if str(x).strip())

                rows.append({
                    "osm_type": element.get("type"),
                    "osm_id": element.get("id"),
                    "location_name": tags.get("name") or tags.get("brand") or "InPost APM",
                    "address": address,
                    "postcode": tags.get("addr:postcode", ""),
                    "latitude": float(lat),
                    "longitude": float(lon),
                    "brand": tags.get("brand", ""),
                    "operator": tags.get("operator", ""),
                    "source": "OpenStreetMap",
                })

            df = pd.DataFrame(rows)
            if df.empty:
                return pd.DataFrame(columns=[
                    "osm_type", "osm_id", "location_name", "address", "postcode",
                    "latitude", "longitude", "brand", "operator", "source"
                ])

            df = df.drop_duplicates(subset=["latitude", "longitude"])
            return df.sort_values(["location_name", "postcode"]).reset_index(drop=True)

        except Exception as exc:
            last_error = exc

    raise RuntimeError(f"Could not retrieve OpenStreetMap data. Last error: {last_error}")


def road_distance_matrix(df: pd.DataFrame) -> pd.DataFrame:
    """Return OSRM driving distances in miles for all selected APM pairs."""
    if len(df) < 2:
        raise ValueError("At least two APMs are needed for a distance matrix.")
    if len(df) > 90:
        raise ValueError(
            "The public OSRM demo service is limited for large matrices. "
            "Select a smaller sample of up to 90 APMs."
        )

    coords = ";".join(
        f"{row.longitude:.6f},{row.latitude:.6f}"
        for row in df.itertuples(index=False)
    )
    url = f"{OSRM_URL}/table/v1/driving/{coords}"
    response = requests.get(
        url,
        params={"annotations": "distance,duration"},
        headers={"User-Agent": USER_AGENT},
        timeout=120,
    )
    response.raise_for_status()
    result = response.json()

    if result.get("code") != "Ok":
        raise RuntimeError(f"OSRM returned: {result.get('code', 'unknown error')}")

    miles = [
        [None if value is None else round(value / 1609.344, 2) for value in row]
        for row in result["distances"]
    ]
    labels = [
        f"{row.location_name} ({row.postcode or row.osm_id})"
        for row in df.itertuples(index=False)
    ]
    return pd.DataFrame(miles, index=labels, columns=labels)


def make_map(df: pd.DataFrame) -> folium.Map:
    centre = [df["latitude"].mean(), df["longitude"].mean()]
    m = folium.Map(location=centre, zoom_start=12, control_scale=True)
    cluster = MarkerCluster(name="InPost APMs").add_to(m)

    for row in df.itertuples(index=False):
        popup = (
            f"<b>{row.location_name}</b><br>"
            f"{row.address or 'Address not recorded in OpenStreetMap'}<br>"
            f"Postcode: {row.postcode or 'Not recorded'}<br>"
            f"OSM ID: {row.osm_type}/{row.osm_id}"
        )
        folium.Marker(
            [row.latitude, row.longitude],
            popup=folium.Popup(popup, max_width=320),
            tooltip=row.location_name,
            icon=folium.Icon(color="blue", icon="inbox", prefix="fa"),
        ).add_to(cluster)

    folium.LayerControl().add_to(m)
    return m


st.title("📦 InPost Glasgow – APM Network Analysis")
st.caption(
    "A geospatial and operational-research study of InPost Automated Parcel Machines. "
    "Staffed parcel shops and other locker operators are excluded."
)

with st.sidebar:
    st.header("Study controls")
    st.write("Study area: Glasgow (approximate bounding box)")
    if st.button("Refresh OpenStreetMap data", use_container_width=True):
        fetch_inpost_apms.clear()
        st.rerun()

    st.divider()
    st.write("Road routing uses the public OSRM demo server and OpenStreetMap road data.")

try:
    with st.spinner("Retrieving InPost APM records from OpenStreetMap..."):
        apms = fetch_inpost_apms()
except Exception as exc:
    st.error(str(exc))
    st.info(
        "The map depends on OpenStreetMap tagging and public Overpass availability. "
        "A missing result does not prove that an InPost APM does not exist."
    )
    st.stop()

if apms.empty:
    st.warning(
        "No InPost APMs were found by this OpenStreetMap query in the study boundary. "
        "This is a data-coverage limitation, not evidence that Glasgow has no InPost lockers."
    )
    st.stop()

c1, c2, c3 = st.columns(3)
c1.metric("APMs found in OSM", len(apms))
c2.metric("Records with address", int(apms["address"].ne("").sum()))
c3.metric("Records with postcode", int(apms["postcode"].ne("").sum()))

tab_map, tab_register, tab_routes = st.tabs(
    ["Map", "APM register", "Road distances"]
)

with tab_map:
    st_folium(make_map(apms), use_container_width=True, height=600)

with tab_register:
    st.subheader("InPost APM register")
    st.dataframe(
        apms[[
            "location_name", "address", "postcode",
            "latitude", "longitude", "osm_type", "osm_id", "source"
        ]],
        use_container_width=True,
        hide_index=True,
    )
    st.download_button(
        "Download APM register (CSV)",
        apms.to_csv(index=False).encode("utf-8"),
        file_name="inpost_glasgow_apm_register.csv",
        mime="text/csv",
    )
    st.caption(
        "Address fields are shown as recorded in OpenStreetMap. Blank address fields "
        "need checking against InPost's official location information."
    )

with tab_routes:
    st.subheader("Road-distance matrix")
    st.write(
        "Calculate driving distances along the OpenStreetMap road network. "
        "These are route distances, not straight-line distances or live-traffic estimates."
    )

    max_select = min(len(apms), 90)
    if len(apms) > 90:
        st.warning("Select no more than 90 APMs for the public OSRM matrix request.")

    labels = [
        f"{r.location_name} | {r.postcode or 'No postcode'} | OSM {r.osm_id}"
        for r in apms.itertuples(index=False)
    ]
    selected_labels = st.multiselect(
        "APMs to include in the matrix",
        options=labels,
        default=labels[:max_select],
        max_selections=90,
    )

    if st.button("Calculate road-distance matrix", type="primary"):
        if len(selected_labels) < 2:
            st.warning("Select at least two APMs.")
        else:
            selected_indices = [labels.index(label) for label in selected_labels]
            subset = apms.iloc[selected_indices].reset_index(drop=True)
            try:
                with st.spinner("Calculating road distances with OSRM..."):
                    matrix = road_distance_matrix(subset)
                st.session_state["distance_matrix"] = matrix
                st.success("Road-distance matrix calculated.")
            except Exception as exc:
                st.error(f"Could not calculate the matrix: {exc}")

    if "distance_matrix" in st.session_state:
        matrix = st.session_state["distance_matrix"]
        st.dataframe(matrix, use_container_width=True)
        st.download_button(
            "Download road-distance matrix (CSV)",
            matrix.to_csv().encode("utf-8"),
            file_name="inpost_glasgow_road_distance_matrix_miles.csv",
            mime="text/csv",
        )

st.divider()
st.caption(
    "Data limitations: this app discovers APMs tagged in OpenStreetMap, so coverage may "
    "be incomplete or out of date. Verify the final location register against InPost's "
    "official locator before using it for business conclusions. Public OSRM routing is "
    "best-effort and may be subject to service limits."
)
