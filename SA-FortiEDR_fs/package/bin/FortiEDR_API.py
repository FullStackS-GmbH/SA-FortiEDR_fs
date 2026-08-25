import json
import logging
import traceback
from datetime import datetime, timedelta
from typing import Any, Optional

import requests
from requests.auth import HTTPBasicAuth
from solnlib import conf_manager

ADDON_NAME = "SA-FortiEDR_fs"


def get_fortiedr_account(
    session_key: str,
    account_name: str,
    logger: Optional[logging.Logger] = None,
):
    if logger is None:
        logger = logging.getLogger(__name__)

    cfm = conf_manager.ConfManager(
        session_key,
        ADDON_NAME,
        realm=f"__REST_CREDENTIAL__#{ADDON_NAME}#configs/conf-sa-fortiedr_fs_account",
    )
    logger.info(f"Getting FortiEDR account credentials for account: {account_name}")
    account_conf_file = cfm.get_conf("sa-fortiedr_fs_account")
    account_conf = account_conf_file.get(account_name)
    if account_conf is None:
        raise KeyError(f"No FortiEDR account configuration found for: {account_name}")

    username = str(account_conf.get("username"))
    password = str(account_conf.get("password"))
    hostname = str(account_conf.get("hostname"))
    organizations = account_conf.get("organizations", [])
    if isinstance(organizations, str):
        organizations = [
            item.strip() for item in organizations.split(",") if item.strip()
        ]
    elif not isinstance(organizations, list):
        organizations = [str(organizations)]

    if username and password and hostname and organizations:
        logger.info(
            f"Successfully fetched FortiEDR account credentials for account: {account_name}"
        )
        return FortiEDRCredentials(username, password, hostname, organizations)

    return None


class FortiEDRCredentials:
    def __init__(
        self, username: str, password: str, hostname: str, organizations: list
    ):
        self.username = username
        self.password = password
        self.hostname = (
            hostname if hostname.startswith("https://") else "https://" + hostname
        )
        self.organizations = (
            organizations if isinstance(organizations, list) else [organizations]
        )

    def __getattr__(self, name):
        if name in self.__dict__:
            return self.__dict__[name]
        raise AttributeError(
            f"'{type(self).__name__}' object has no attribute '{name}'"
        )


class FortiEDRAPI:
    def __init__(
        self, credentials: FortiEDRCredentials, logger: logging.Logger, checkpointer
    ):
        self.credentials = credentials
        self.logger = logger or logging.getLogger(__name__)
        self.checkpointer = checkpointer
        self.base_url = self.credentials.hostname.rstrip("/")
        self.token = None
        self.auth = HTTPBasicAuth(self.credentials.username, self.credentials.password)
        self.authenticate()

    def authenticate(self):
        self.logger.info("Authenticating with FortiEDR API")
        self.token = self.credentials.username
        self.logger.info("Successfully authenticated with FortiEDR API")
        return self.token

    def fetch_events(self, start_date: datetime):
        organizations = self.credentials.organizations or []
        last_checkpoint = (
            self.checkpointer.get("forti_last_fetched_events")
            if self.checkpointer
            else None
        )

        if last_checkpoint is None:
            from_datetime = datetime.now() - timedelta(days=30)
        else:
            from_datetime = datetime.fromtimestamp(float(last_checkpoint))

        if start_date is not None:
            from_datetime = max(from_datetime, start_date)

        from_time = from_datetime.strftime("%Y-%m-%d %H:%M:%S")
        to = datetime.now()
        to_time = to.strftime("%Y-%m-%d %H:%M:%S")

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
                (
                    "events",
                    self.doPagedRequest(
                        endpoint="/events/list-events", inputParams=request_params
                    ),
                ),
                (
                    "application events",
                    self.doPagedRequest(
                        endpoint="/events/list-events",
                        inputParams={**request_params, "applicationControl": True},
                    ),
                ),
                (
                    "archived events",
                    self.doPagedRequest(
                        endpoint="/events/list-events",
                        inputParams={**request_params, "archived": True},
                    ),
                ),
            ]

            error_counter = 0
            for label, result in fetches:
                status, payload = result
                if status:
                    results.extend(payload if isinstance(payload, list) else [payload])
                else:
                    self.logger.error(
                        f"There was an error with fetching the {label}: {payload}"
                    )
                    error_counter += 1

            if error_counter == len(fetches):
                return None

        if self.checkpointer is not None:
            self.checkpointer.update("forti_last_fetched_events", to.timestamp())
        return results

    def doPagedRequest(
        self,
        endpoint: str,
        inputParams: dict,
        pagingIndex: int = 0,
        onlyCurrentPage: bool = False,
        itemsPerPage: int = 1000,
    ):
        url = self.base_url + endpoint
        input_params = dict(inputParams)
        full_response = []

        try:
            while True:
                params = dict(input_params)
                params["pageNumber"] = pagingIndex
                params["itemsPerPage"] = itemsPerPage

                if onlyCurrentPage:
                    return self.do_request(params, url)

                status, response = self.do_request(params, url)
                if not status:
                    return False, response

                payload = self._parse_response(response)
                if payload is None:
                    return False, "Empty response body"

                if isinstance(payload, list):
                    full_response.extend(payload)
                    if len(payload) < itemsPerPage:
                        break
                else:
                    full_response.append(payload)
                    break

                pagingIndex += 1

        except Exception:
            self.logger.error(traceback.format_exc())
            return False, traceback.format_exc()

        return True, full_response

    def _parse_response(self, response: Any):
        if hasattr(response, "json"):
            try:
                payload = response.json()
                return payload
            except ValueError:
                return response.text
        if isinstance(response, str):
            try:
                return json.loads(response)
            except json.JSONDecodeError:
                return response
        return response

    def do_request(self, inputParams: dict, url: str = None):
        """
        :return: (true if succeed, response)
                 (false if failed, exception as string)
        """
        if url is None:
            url = self.base_url

        try:
            response = requests.get(
                url,
                params=inputParams,
                auth=self.auth,
                verify=False,
                timeout=60,
            )
            if response.status_code != 200:
                try:
                    err_dict = response.json()
                    error_message = err_dict.get("errorMessage", str(err_dict))
                except ValueError:
                    error_message = response.text
                return (
                    False,
                    f"Error: HTTP status {response.status_code} - {error_message}",
                )
            return True, response
        except Exception as exc:
            return False, str(exc)
