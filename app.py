
import streamlit as st
import pandas as pd
import requests
import folium

from streamlit_folium import st_folium
from folium.plugins import MarkerCluster
from geopy.distance import geodesic
from datetime import datetime, timezone


# --------------------------------------------------
# PAGE CONFIGURATION
# --------------------------------------------------

st.set_page_config(
    page_title="InPost Stirling Network",
    page_icon="📦",
    layout="wide"
)

st.title("📦 InPost Stirling – Geospatial Network")
st.caption(
    "Geographical mapping and distance analysis "
    "of InPost Automated Parcel Machines"
)

# Stirling city centre reference
STIRLING_CENTRE = (56.1165, -3.9369)

# Initial study boundary: Stirling and surrounding areas
BBOX = (56.07, -4.02, 56.17, -3.82)

OVERPASS_URL = "https://overpass-api.de/api/interpreter"


# --------------------------------------------------
# DATA RETRIEVAL
# --------------------------------------------------

@st.cache_data(ttl=3600, show_spinner=False)
def get_locker_data():

    south, west, north, east = BBOX

    query = f"""
    [out:json][timeout:45];
    (
      nwr["amenity"="parcel_locker"]
         ["brand"~"InPost",i]
         ({south},{west},{north},{east});

      nwr["amenity"="parcel_locker"]
         ["operator"~"InPost",i]
         ({south},{west},{north},{east});

      nwr["amenity"="parcel_locker"]
         ["name"~"InPost",i]
         ({south},{west},{north},{east});
    );
    out center tags;
    """

    response = requests.post(
        OVERPASS_URL,
        data={"data": query},
        timeout=60,
        headers={"User-Agent": "InPostStirlingPortfolio/1.0"}
    )

    response.raise_for_status()

    elements = response.json().get("elements", [])

    records = []
    seen = set()

    for element in elements:

        osm_id = element.get("id")

        if osm_id in seen:
            continue

        seen.add(osm_id)

        tags = element.get("tags", {})

        lat = element.get("lat")
        lon = element.get("lon")

        # Ways and relations use their centre coordinates
        if lat is None:
            centre = element.get("center", {})
            lat = centre.get("lat")
            lon = centre.get("lon")

        if lat is None or lon is None:
            continue

        records.append({
            "OSM ID": osm_id,
            "Name": tags.get("name", "InPost Locker"),
            "Address": tags.get("addr:street", ""),
            "Postcode": tags.get("addr:postcode", ""),
            "Brand": tags.get("brand", ""),
            "Operator": tags.get("operator", ""),
            "Latitude": lat,
            "Longitude": lon,
            "Source": "OpenStreetMap"
        })

    return pd.DataFrame(records)


# --------------------------------------------------
# DISTANCE CALCULATIONS
# --------------------------------------------------

def calculate_distances(df):

    if df.empty:
        return df

    df = df.copy()

    df["Centre Distance (miles)"] = df.apply(
        lambda row: round(
            geodesic(
                STIRLING_CENTRE,
                (row["Latitude"], row["Longitude"])
            ).miles,
            2
        ),
        axis=1
    )

    nearest_distances = []

    for index, row in df.iterrows():

        current = (row["Latitude"], row["Longitude"])

        other_locations = df.drop(index)

        if other_locations.empty:
            nearest_distances.append(None)
            continue

        distances = other_locations.apply(
            lambda other: geodesic(
                current,
                (other["Latitude"], other["Longitude"])
            ).miles,
            axis=1
        )

        nearest_distances.append(round(distances.min(), 2))

    df["Nearest Locker (miles)"] = nearest_distances

    return df


# --------------------------------------------------
# SIDEBAR
# --------------------------------------------------

st.sidebar.header("Network Controls")

if st.sidebar.button("Refresh OpenStreetMap data"):
    get_locker_data.clear()
    st.rerun()

st.sidebar.caption(
    "Data is retrieved from OpenStreetMap. "
    "Coverage depends on community mapping."
)


# --------------------------------------------------
# LOAD DATA
# --------------------------------------------------

try:

    with st.spinner("Retrieving Stirling locker locations..."):
        df = get_locker_data()

except requests.RequestException as error:

    st.error(f"Unable to retrieve OpenStreetMap data: {error}")
    st.info(
        "Please retry later. The Overpass service may be temporarily "
        "unavailable."
    )
    st.stop()

if df.empty:

    st.warning(
        "No InPost APM records were returned. "
        "This does not mean that Stirling has no lockers. "
        "OpenStreetMap coverage may be incomplete."
    )
    st.stop()

df = calculate_distances(df)

# --------------------------------------------------
# KPI SUMMARY
# --------------------------------------------------

col1, col2, col3 = st.columns(3)

col1.metric(
    "Mapped APM records",
    len(df)
)

col2.metric(
    "Average distance from centre",
    f"{df['Centre Distance (miles)'].mean():.2f} miles"
)

col3.metric(
    "Average nearest-neighbour distance",
    f"{df['Nearest Locker (miles)'].mean():.2f} miles"
)


# --------------------------------------------------
# INTERACTIVE MAP
# --------------------------------------------------

st.subheader("Geographical distribution")

m = folium.Map(
    location=STIRLING_CENTRE,
    zoom_start=13,
    tiles="OpenStreetMap"
)

cluster = MarkerCluster().add_to(m)

# Stirling city centre reference
folium.Marker(
    STIRLING_CENTRE,
    tooltip="Stirling City Centre",
    popup="Distance reference point",
    icon=folium.Icon(color="red", icon="info-sign")
).add_to(m)

for _, row in df.iterrows():

    popup = f"""
    <b>{row['Name']}</b><br>
    Address: {row['Address']}<br>
    Postcode: {row['Postcode']}<br>
    Centre distance: {row['Centre Distance (miles)']} miles<br>
    Nearest locker: {row['Nearest Locker (miles)']} miles<br>
    OSM ID: {row['OSM ID']}
    """

    folium.Marker(
        location=[
            row["Latitude"],
            row["Longitude"]
        ],
        tooltip=row["Name"],
        popup=folium.Popup(popup, max_width=300),
        icon=folium.Icon(
            color="blue",
            icon="inbox"
        )
    ).add_to(cluster)

folium.Circle(
    STIRLING_CENTRE,
    radius=1609.34,
    color="green",
    fill=False,
    tooltip="One mile from city centre"
).add_to(m)

st_folium(
    m,
    width=None,
    height=600,
    returned_objects=[]
)


# --------------------------------------------------
# LOCATION REGISTER
# --------------------------------------------------

st.subheader("Locker location register")

search = st.text_input(
    "Search by location, address or postcode"
)

filtered = df.copy()

if search:

    filtered = filtered[
        filtered.astype(str).apply(
            lambda column: column.str.contains(
                search,
                case=False,
                na=False
            )
        ).any(axis=1)
    ]

display_columns = [
    "OSM ID",
    "Name",
    "Address",
    "Postcode",
    "Latitude",
    "Longitude",
    "Centre Distance (miles)",
    "Nearest Locker (miles)"
]

st.dataframe(
    filtered[display_columns],
    use_container_width=True,
    hide_index=True
)


# --------------------------------------------------
# EXPORT
# --------------------------------------------------

csv = df.to_csv(index=False).encode("utf-8")

st.download_button(
    label="Download locker dataset (CSV)",
    data=csv,
    file_name="inpost_stirling_apms.csv",
    mime="text/csv"
)


# --------------------------------------------------
# DATA QUALITY
# --------------------------------------------------

with st.expander("Data source and methodology"):

    st.write(
        "Source: OpenStreetMap / Overpass API."
    )

    st.write(
        "Locations are selected using the amenity=parcel_locker "
        "tag and InPost brand, operator or name information."
    )

    st.write(
        "Distances are geodesic straight-line distances, "
        "not driving or walking distances."
    )

    st.write(
        "The dataset represents mapped records, not a verified "
        "complete inventory of operational InPost lockers."
    )

    st.write(
        "Stirling centre reference: 56.1165, -3.9369."
    )

    st.write(
        "Last retrieved: "
        + datetime.now(timezone.utc).strftime("%d %B %Y %H:%M UTC")
    )

st.caption(
    "InPost Stirling Geospatial Project | Python · Streamlit · Folium"
)
