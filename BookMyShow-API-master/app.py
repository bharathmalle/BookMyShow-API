from bs4 import BeautifulSoup
from flask import Flask, abort, request, jsonify
from requests import get
from json import loads
from collections import defaultdict
import urllib.parse

app = Flask(__name__)
app.config["JSON_SORT_KEYS"] = False
app.config["DEBUG"] = True

baseUrl = "https://in.bookmyshow.com"
headers = {"User-Agent": "Mozilla/5.0"}


@app.route('/')
def hello_world():
    return 'BookMyShow API'


@app.errorhandler(404)
def pageNotFound(e):
    return "Error 404, Page not found."


@app.route('/<city>/', methods=["GET", "POST"])
def sendNowShowing(city):
    try:
        data = loads(request.data or "{}")   # safe parse
    except Exception:
        data = {}

    event = "Movies"
    dimensions = data.get('dimensions')
    languages = data.get('languages')
    return jsonify(getNowShowing(city, event, languages, dimensions))


def getNowShowing(city, event, languages=None, dimensions=None):
    url = f"{baseUrl}/{city}/{event}".lower()
    try:
        bmsNowShowingContent = get(url, headers=headers)
    except Exception as e:
        print('Exception Occurred: ', e)
        return 'Could not reach BookMyShow.com'
    else:
        if bmsNowShowingContent.status_code == 404:
            abort(404, "City/Event not supported")
        else:
            soup = BeautifulSoup(bmsNowShowingContent.text, 'html5lib')
            movieUrls = {}
            for tag in soup.find_all("div", {"class": "movie-card-container"}):
                img = tag.find("img", {"class": "__poster __animated"})
                movie = {
                    'name': img['alt'],
                    'movieUrl': tag.find('a', recursive=True)['href'],
                    'imageUrl': img['data-src'],
                    'languages': tag['data-language-filter'][1:].split('|'),
                    'dimensions': tag['data-dimension-filter'][1:].split('|')
                }
                if dimensions is not None:
                    if not any(dimen in movie['dimensions'] for dimen in dimensions):
                        continue
                if languages is not None:
                    if not any(lang in movie['languages'] for lang in languages):
                        continue
                movieUrls[movie['name']] = movie
            if len(movieUrls) <= 0:
                raise Exception('Data not received from BookMyShow.com')
            return movieUrls


def fetchSeatAvailability(eventCode, venueCode, date, showtime):
    """Call hidden BMS API to get seat counts."""
    url = f"{baseUrl}/serv/getData"
    params = {
        "cmd": "GETSEATLAYOUT",
        "eventCode": eventCode,
        "venueCode": venueCode,
        "date": date,
        "showtime": showtime
    }
    resp = get(url, params=params, headers=headers)
    data = resp.json()

    seat_summary = defaultdict(lambda: {"available_count": 0, "booked_count": 0, "total_count": 0})

    for seat in data.get("seatLayout", []):
        cat = seat.get("c", "Unknown")
        status = seat.get("s")
        if status == "1":  # available
            seat_summary[cat]["available_count"] += 1
        else:  # booked or blocked
            seat_summary[cat]["booked_count"] += 1
        seat_summary[cat]["total_count"] += 1

    seat_types = []
    for stype, counts in seat_summary.items():
        seat_types.append({"name": stype, **counts})
    return seat_types


def getVenueDataWithUrl(url):
    theatres_page_content = get(url, headers=headers)
    soup = BeautifulSoup(theatres_page_content.text, 'html5lib')

    venue_data = []
    venues = soup.find("ul", {"id": "venuelist"})
    if not venues:
        return jsonify({"details": []})

    for venue in venues.find_all("li", {"class": "list"}):
        venue_name = venue.find("a", {"class": "__venue-name"}).text.strip()
        venue_code = venue.get("id", "").replace("venue-", "")
        current_venue = {"name": venue_name, "timings": []}

        for timings in venue.find_all("a", {"class": "__showtime-link"}):
            showtime_text = timings.text.strip()[:8]
            data_link = timings.get("data-link")
            if not data_link:
                continue

            parsed = urllib.parse.urlparse(data_link)
            q = urllib.parse.parse_qs(parsed.query)

            eventCode = q.get("eventCode", [""])[0]
            date = q.get("date", [""])[0]
            showtime = q.get("showtime", [""])[0]

            seat_types = []
            try:
                seat_types = fetchSeatAvailability(eventCode, venue_code, date, showtime)
            except Exception as e:
                print("Seat fetch error:", e)

            current_timing = {
                "show_time": showtime_text,
                "seat_type": seat_types
            }
            current_venue['timings'].append(current_timing)

        venue_data.append(current_venue)

    return jsonify({"details": venue_data})


def getVenueDataWithLangAndDimenUrl(langDimUrl, language, dimension):
    movieUrl = None
    movie_page_content = get(langDimUrl, headers=headers)
    if movie_page_content.status_code != 200:
        raise Exception("Network error, please try again")

    soup = BeautifulSoup(movie_page_content.text, 'html5lib')

    tag = soup.find("div", {"id": "languageAndDimension"})
    for langs in tag.find_all("div", {"class": "format-heading"}):
        lang_from_site = langs.text.strip()
        dimensions = langs.next_sibling.next_sibling
        if lang_from_site == language:
            for dimen in dimensions.find_all("a", {"class": "dimension-pill"}):
                if dimen.text == dimension:
                    movieUrl = dimen['href']
                    break

    if movieUrl is None:
        return "Couldn't find the movie with given language and dimension."
    return getVenueDataWithUrl(baseUrl + movieUrl)


@app.route('/<city>/venues/', methods=["GET", "POST"])
def getVenuesData(city):
    try:
        requestData = loads(request.data or "{}")   # safe parse
    except Exception:
        requestData = {}

    movieUrl = requestData.get('movieUrl')

    if movieUrl is not None:
        return getVenueDataWithUrl(movieUrl)

    dimension = requestData.get('dimension')
    language = requestData.get('language')
    langDimUrl = requestData.get('langDimUrl')

    if dimension is None:
        return "Dimension not provided"
    if language is None:
        return "Language not provided"

    if langDimUrl is not None:
        return getVenueDataWithLangAndDimenUrl(langDimUrl, language, dimension)

    movieName = requestData.get('movieName')
    if movieName is None:
        return "Movie name not provided"
    nowShowing = getNowShowing(city, "movies", [language], [dimension])
    if movieName not in nowShowing:
        return jsonify({"available": nowShowing})
    return getVenueDataWithLangAndDimenUrl(baseUrl + nowShowing[movieName]['movieUrl'], language, dimension)


if __name__ == '__main__':
    app.run()
