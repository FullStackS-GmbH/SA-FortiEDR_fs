import json
import logging
from datetime import datetime
from http import HTTPStatus
from typing import Any
from requests.auth import HTTPBasicAuth

import curlify
import requests
from solnlib import conf_manager

ADDON_NAME = "SA-FortiEDR_fs"


def _normalize_conf_string(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip()


def get_fortiedr_account(
    session_key: str, account_name: str, logger: logging.Logger
) -> "FortiEDRCredentials":
    cfm = conf_manager.ConfManager(
        session_key,
        ADDON_NAME,
        realm=f"__REST_CREDENTIAL__#{ADDON_NAME}#configs/conf-sa-fortiedr_fs_account",
    )
    logger.debug(f"Getting FortiEDR account credentials for account: {account_name}")
    account_conf_file = cfm.get_conf("sa-fortiedr_fs_account")
    account_conf = account_conf_file.get(account_name)
    if account_conf is None:
        raise KeyError(f"No FortiEDR account configuration found for: {account_name}")

    username = _normalize_conf_string(account_conf.get("username"))
    password = _normalize_conf_string(account_conf.get("password"))
    hostname = _normalize_conf_string(account_conf.get("hostname"))
    organizations = account_conf.get("organizations", [])
    if isinstance(organizations, str):
        organizations = [
            item.strip() for item in organizations.split(",") if item.strip()
        ]

    if username and password and hostname and organizations:
        logger.debug(
            f"Successfully fetched FortiEDR account credentials for account: {account_name}"
        )
        return FortiEDRCredentials(username, password, hostname, organizations)

    return None


class FortiEDRCredentials:
    def __init__(
        self, username: str, password: str, hostname: str, organizations: list
    ):
        self.auth = HTTPBasicAuth(username, password)
        self.hostname = (
            hostname.rstrip("/")
            if hostname.startswith("https://")
            else "https://" + hostname
        )
        self.hostname = f"{self.hostname}/management-rest"
        self.organizations = organizations

    def __getattr__(self, name):
        if name in self.__dict__:
            return self.__dict__[name]
        raise AttributeError(
            f"'{type(self).__name__}' object has no attribute '{name}'"
        )


class FortiEDRAPI:
    def __init__(self, credentials: FortiEDRCredentials, logger: logging.Logger):
        self.credentials = credentials
        self.logger = logger

    def fetch_inventory(self):
        organizations = self.credentials.organizations
        results = []
        for organization in organizations:
            collectors = self.doPagedRequest(
                endpoint="/inventory/list-collectors",
                inputParams={"organization": organization},
            )
            if collectors[0]:
                results.append(collectors[1])
            else:
                self.logger.error(f"There was an error: {collectors[1]}")
                return None
        return results

    def fetch_aggregators(self):
        organizations = self.credentials.organizations
        results = []
        url = f"{self.credentials.hostname}/inventory/list-aggregators"
        for organization in organizations:
            aggregators = self.do_request(
                url=url,
                inputParams={"organization": organization},
            )
            if aggregators[0]:
                results.append(aggregators[1].text)
            else:
                self.logger.error(f"There was an error: {aggregators[1]}")
                return None
        return results

    def fetch_cores(self):
        organizations = self.credentials.organizations
        results = []
        url = f"{self.credentials.hostname}/inventory/list-cores"
        for organization in organizations:
            cores = self.do_request(
                url=url,
                inputParams={"organization": organization},
            )
            if cores[0]:
                results.append(cores[1].text)
            else:
                self.logger.error(f"There was an error: {cores[1]}")
                return None
        return results

    def fetch_repositories(self):
        results = []
        repositories = self.doPagedRequest(
            endpoint="/inventory/list-repositories",
            inputParams={},
        )
        if repositories[0]:
            results.append(repositories[1])
        else:
            self.logger.error(f"There was an error: {repositories[1]}")
            return None
        return results

    def fetch_system_summary(self):
        organizations = self.credentials.organizations
        results = []
        for organization in organizations:
            collectors = self.doPagedRequest(
                endpoint="/admin/list-system-summary",
                inputParams={"organization": organization},
            )
            if collectors[0]:
                results.append(collectors[1])
            else:
                self.logger.error(f"There was an error: {collectors[1]}")
                return None
        return results

    def fetch_events(self, start_date: datetime, end_date: datetime):
        organizations = self.credentials.organizations or []
        from_time = start_date.strftime("%Y-%m-%d %H:%M:%S")
        to_time = end_date.strftime("%Y-%m-%d %H:%M:%S")
        self.logger.info(
            f"Fetching events with last seen between {from_time} and {to_time}"
        )
        results = []
        for organization in organizations:
            request_params = {
                "organization": organization,
                "lastSeenFrom": from_time,
                "lastSeenTo": to_time,
            }
            fetches = [
                request_params,
                {**request_params, "applicationControl": "true"},
                {**request_params, "archived": "true"},
            ]
            url = f"{self.credentials.hostname}/events/list-events"
            error_counter = 0
            for params in fetches:
                status, payload = self.do_request(url, params)
                if status:
                    results.append(payload.text)
                else:
                    self.logger.error(
                        f"There was an error with fetching Events for organization={organization} url={url} params={json.dumps(params, sort_keys=True, default=str)} error={payload}"
                    )
                    error_counter += 1

            if error_counter == len(fetches):
                return None

        return results

    def fetch_exceptions(self, start_date: datetime):
        url = self.credentials.hostname + "/exceptions/list-exceptions"
        organizations = self.credentials.organizations
        from_time = start_date.strftime("%Y-%m-%d %H:%M:%S")
        self.logger.info(f"Fetching exceptions that were created after {from_time}")
        results = []
        for organization in organizations:
            collectors_events = self.do_request(
                url=url,
                inputParams={
                    "organization": organization,
                    "createdAfter": from_time,
                },
            )
            if collectors_events[0]:
                results.append(collectors_events[1].text)
            else:
                self.logger.error(
                    f"There was an error with fetching the exceptions: {collectors_events[1]}"
                )
                return None
        return results

    def doPagedRequest(
        self,
        endpoint: str,
        inputParams: dict,
        pagingIndex: int = 0,
        onlyCurrentPage: bool = False,
        itemsPerPage: int = 1000,
    ):
        url = f"{self.credentials.hostname}{endpoint}"
        input_params = inputParams
        should_continue = True

        fullResponse = ""
        try:
            while should_continue:
                input_params["pageNumber"] = pagingIndex
                input_params["itemsPerPage"] = itemsPerPage
                if onlyCurrentPage:
                    return self.do_request(url, input_params)

                status, response = self.do_request(url, input_params)

                if status is True:
                    byte_data = bytes(response.text, "utf-8")  # Convert to actual bytes
                    text = byte_data.decode("utf-8")
                    requestItems = len(json.loads(text))

                    # translate to a valid json again afte aggregation
                    if requestItems > 0:
                        fullResponse += text[1:-1]  # we cut the first and last []

                    if requestItems != itemsPerPage:
                        should_continue = False
                    else:
                        # make it a valid json again
                        fullResponse += ","
                else:
                    return False, response

                if should_continue:
                    pagingIndex += 1

        except Exception as exc:
            self.logger.exception("Failed to process paginated response from %s", url)
            return False, str(exc)

        # we return the last response back, but with the text of
        # the entire response
        fullResponse = "[" + fullResponse.rstrip(",") + "]"
        return True, fullResponse

    def do_request(self, url: str, inputParams: dict):
        """
        :return: (true if succeed, response)
                 (false if failed, exception as string)
        """

        try:
            response = requests.get(
                url,
                params=inputParams,
                auth=self.credentials.auth,
                verify=False,
            )
        except requests.RequestException as exc:
            self.logger.error("Request to %s failed: %s", url, exc)
            return False, str(exc)

        if response.status_code == 200:
            return True, response

        try:
            http_code_str = HTTPStatus(response.status_code).phrase
        except ValueError:
            http_code_str = response.reason or "Unknown status"

        safe_request = response.request.copy()
        if "Authorization" in safe_request.headers:
            safe_request.headers["Authorization"] = "[REDACTED]"
        self.logger.error(
            "HTTP request failed: status=%s reason=%s curl=%s response=%s",
            response.status_code,
            http_code_str,
            curlify.to_curl(safe_request),
            response.text,
        )
        try:
            error_body = json.loads(response.text)
        except json.JSONDecodeError:
            error_body = None
        response_error = (
            error_body.get("errorMessage", "unknown")
            if isinstance(error_body, dict)
            else "unknown"
        )
        return (
            False,
            f"Error: HTTP status {response.status_code} - {http_code_str}, response error {response_error}",
        )
