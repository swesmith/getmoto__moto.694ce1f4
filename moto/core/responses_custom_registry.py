# This will only exist in responses >= 0.17
from urllib.parse import urlunparse

import responses
from typing import Any, List, Tuple, Optional

from .custom_responses_mock import CallbackResponse, not_implemented_callback
from .utils import get_equivalent_url_in_aws_domain


class CustomRegistry(responses.registries.FirstMatchRegistry):
    """
    Custom Registry that returns requests in an order that makes sense for Moto:
     - Implemented callbacks take precedence over non-implemented-callbacks
     - CallbackResponses are not discarded after first use - users can mock the same URL as often as they like
    """

    @property
    def registered(self) -> List[responses.BaseResponse]:
        res = []
        for resps in self._registered.values():
            res += resps
        return res

    def add(self, response: responses.BaseResponse) -> responses.BaseResponse:
        if response not in self.registered:
            super().add(response)
        return response

    def replace(self, response: responses.BaseResponse) -> responses.BaseResponse:
        registered = self._registered[response.method]
        try:
            index = registered.index(response)
        except ValueError:
            raise ValueError(f"Response is not registered for URL {response.url}")
        registered[index] = response
        return response

    def remove(self, response: responses.BaseResponse) -> List[responses.BaseResponse]:
        removed_responses = []
        registered = self._registered[response.method]
        while response in registered:
            registered.remove(response)
            removed_responses.append(response)
        return removed_responses

    def find(self, request: Any) -> Tuple[Optional[responses.BaseResponse], List[str]]:
        all_possibles = responses._default_mock._registry.registered + self.registered
        found = []
        match_failed_reasons = []

        # Handle non-standard AWS endpoint hostnames from ISO regions or custom S3 endpoints.
        parsed_url, url_was_modified = get_equivalent_url_in_aws_domain(request.url)
        if url_was_modified:
            url_with_standard_aws_domain = urlunparse(parsed_url)
            request_with_standard_aws_domain = request.copy()
            request_with_standard_aws_domain.prepare_url(
                url_with_standard_aws_domain, {}
            )
        else:
            request_with_standard_aws_domain = request

        for response in all_possibles:
            match_result, reason = response.matches(request_with_standard_aws_domain)
            if match_result:
                found.append(response)
            else:
                match_failed_reasons.append(reason)

        # Look for implemented callbacks first
        implemented_matches = [
            m
            for m in found
            if type(m) is not CallbackResponse or m.callback != not_implemented_callback
        ]
        if implemented_matches:
            for match in implemented_matches:
                if type(match) == responses.CallbackResponse:
                    return match, match_failed_reasons
            return implemented_matches[0], match_failed_reasons
        elif found:
            return found[0], match_failed_reasons
        else:
            return None, match_failed_reasons