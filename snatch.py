#!/usr/bin/env python3
"""Ask Oracle Cloud for a free VM again and again until capacity opens up.

It tries these shapes in a loop, in your home region:
  1. VM.Standard.A1.Flex   2 OCPU / 12 GB   (Arm, Always Free)
  2. VM.Standard.A1.Flex   1 OCPU /  6 GB   (Arm, Always Free)
  3. VM.Standard.E2.1.Micro 1/8 OCPU / 1 GB (AMD, Always Free)

It stops at the first instance that Oracle accepts, prints its public IP,
and exits. Ctrl+C stops it at any time.

Needs: the OCI Python SDK (`python -m pip install oci`) and a
`~/.oci/config` file made from the console API key (see README.md).
"""

from __future__ import annotations

import argparse
import os
import random
import sys
import time

import oci


SHAPES = [
    # (shape, ocpus, memory_gb, needs_shape_config)
    ("VM.Standard.A1.Flex", 2.0, 12.0, True),
    ("VM.Standard.A1.Flex", 1.0, 6.0, True),
    ("VM.Standard.E2.1.Micro", None, None, False),
]

RETRY_SECONDS = 15
# Wait a little more or less each round, so tries do not always land on the same second.
JITTER_SECONDS = 3
# On 429 (too many requests) wait this long, then double each round, up to the max.
RATE_LIMIT_MIN_SECONDS = 60
RATE_LIMIT_MAX_SECONDS = 600


def log(msg: str) -> None:
    print(time.strftime("%H:%M:%S"), msg, flush=True)


def is_capacity_error(exc: oci.exceptions.ServiceError) -> bool:
    text = f"{exc.code} {exc.message}".lower()
    return (
        "out of host capacity" in text
        or "out of capacity" in text
        or "capacity" in text
        or exc.status in (429, 500, 503)
    )


def existing_instance(compute: oci.core.ComputeClient, compartment_id: str, name: str):
    """Return an instance with this name that is not terminated, if any."""
    instances = oci.pagination.list_call_get_all_results(
        compute.list_instances, compartment_id, display_name=name
    ).data
    for instance in instances:
        if instance.lifecycle_state not in ("TERMINATED", "TERMINATING"):
            return instance
    return None


def find_subnet(network: oci.core.VirtualNetworkClient, compartment_id: str, name: str):
    subnets = oci.pagination.list_call_get_all_results(
        network.list_subnets, compartment_id
    ).data
    for subnet in subnets:
        if subnet.display_name == name:
            return subnet
    names = ", ".join(sorted(s.display_name for s in subnets)) or "none"
    raise SystemExit(f"No subnet named {name!r}. Subnets found: {names}")


def find_image(
    compute: oci.core.ComputeClient, compartment_id: str, shape: str, cache: dict
):
    if shape in cache:
        return cache[shape]
    images = oci.pagination.list_call_get_all_results(
        compute.list_images,
        compartment_id,
        operating_system="Canonical Ubuntu",
        shape=shape,
        sort_by="TIMECREATED",
        sort_order="DESC",
    ).data
    wanted = [
        img
        for img in images
        if "24.04" in img.display_name and "Minimal" not in img.display_name
    ]
    if not wanted:
        raise SystemExit(f"No Canonical Ubuntu 24.04 image for shape {shape}.")
    cache[shape] = wanted[0]
    return wanted[0]


def try_launch(
    compute,
    compartment_id,
    availability_domain,
    subnet_id,
    ssh_public_key,
    display_name,
    shape,
    ocpus,
    memory_gb,
    needs_shape_config,
    image_cache,
):
    image = find_image(compute, compartment_id, shape, image_cache)

    shape_config = None
    if needs_shape_config:
        shape_config = oci.core.models.LaunchInstanceShapeConfigDetails(
            ocpus=float(ocpus), memory_in_gbs=float(memory_gb)
        )

    details = oci.core.models.LaunchInstanceDetails(
        compartment_id=compartment_id,
        availability_domain=availability_domain,
        display_name=display_name,
        shape=shape,
        shape_config=shape_config,
        source_details=oci.core.models.InstanceSourceViaImageDetails(
            image_id=image.id
        ),
        create_vnic_details=oci.core.models.CreateVnicDetails(
            subnet_id=subnet_id,
            assign_public_ip=True,
            display_name="lankaedu-vnic",
        ),
        metadata={"ssh_authorized_keys": ssh_public_key},
    )
    return compute.launch_instance(details).data


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--name", default="lankaedu-api", help="instance name")
    parser.add_argument(
        "--subnet", default="lankaedu-public-subnet", help="subnet display name"
    )
    parser.add_argument(
        "--pubkey",
        default=os.path.expanduser("~/.ssh/lankaedu_oracle.pub"),
        help="path to the SSH public key",
    )
    parser.add_argument(
        "--config",
        default=oci.config.DEFAULT_LOCATION,
        help="path to the OCI config file",
    )
    parser.add_argument(
        "--once", action="store_true", help="try one round, then stop"
    )
    parser.add_argument(
        "--minutes",
        type=float,
        default=0,
        help="keep trying for this many minutes, then stop (0 = forever)",
    )
    args = parser.parse_args()

    if not os.path.isfile(args.pubkey):
        raise SystemExit(f"SSH public key not found: {args.pubkey}")
    with open(args.pubkey, "r", encoding="utf-8") as handle:
        ssh_public_key = handle.read().strip()

    config = oci.config.from_file(args.config)
    oci.config.validate_config(config)

    tenancy = config["tenancy"]
    identity = oci.identity.IdentityClient(config)
    compute = oci.core.ComputeClient(config)
    network = oci.core.VirtualNetworkClient(config)

    already = existing_instance(compute, tenancy, args.name)
    if already is not None:
        log(f"instance {args.name!r} already exists: {already.lifecycle_state}")
        log("nothing to do. Stop here, or delete that instance first.")
        return 0

    availability_domain = identity.list_availability_domains(tenancy).data[0].name
    subnet = find_subnet(network, tenancy, args.subnet)

    log(f"region:   {config['region']}")
    log(f"AD:       {availability_domain}")
    log(f"subnet:   {subnet.display_name}")
    low = RETRY_SECONDS - JITTER_SECONDS
    high = RETRY_SECONDS + JITTER_SECONDS
    log(f"retry:    every {low} to {high}s (Ctrl+C stops)")

    image_cache: dict = {}
    attempt = 0
    started = time.monotonic()
    rate_limit_wait = 0
    while True:
        attempt += 1
        rate_limited = False
        got_answer = False
        for shape, ocpus, memory_gb, needs_shape_config in SHAPES:
            size = (
                f"{ocpus:g} OCPU / {memory_gb:g} GB"
                if needs_shape_config
                else "1/8 OCPU / 1 GB"
            )
            try:
                instance = try_launch(
                    compute,
                    tenancy,
                    availability_domain,
                    subnet.id,
                    ssh_public_key,
                    args.name,
                    shape,
                    ocpus,
                    memory_gb,
                    needs_shape_config,
                    image_cache,
                )
            except oci.exceptions.ServiceError as exc:
                if exc.status == 429:
                    rate_limited = True
                    log(f"round {attempt}: {shape} {size}: too many requests (429), wait more")
                    continue
                if is_capacity_error(exc):
                    got_answer = True
                    log(f"round {attempt}: {shape} {size}: no capacity")
                    continue
                log(f"round {attempt}: {shape} {size}: {exc.code}: {exc.message}")
                continue

            log(f"created: {instance.display_name} ({shape} {size})")
            log("waiting for the instance to be RUNNING ...")
            oci.wait_until(
                compute,
                compute.get_instance(instance.id),
                "lifecycle_state",
                "RUNNING",
                max_wait_seconds=600,
            )
            vnics = oci.pagination.list_call_get_all_results(
                compute.list_vnic_attachments, tenancy, instance_id=instance.id
            ).data
            public_ip = None
            for attachment in vnics:
                vnic = network.get_vnic(attachment.vnic_id).data
                if vnic.public_ip:
                    public_ip = vnic.public_ip
                    break
            log(f"state:    {compute.get_instance(instance.id).data.lifecycle_state}")
            log(f"public IP: {public_ip}")
            log("Next: reserve the IP in the console, open port 5000, then send me the IP.")
            return 0

        if args.once:
            log("one round done, no capacity. Run again without --once to keep trying.")
            return 1
        if args.minutes and time.monotonic() - started >= args.minutes * 60:
            log(f"{args.minutes:g} minutes used, still no capacity. Next run tries again.")
            return 1
        if got_answer:
            rate_limit_wait = 0
        if rate_limited:
            if rate_limit_wait == 0:
                rate_limit_wait = RATE_LIMIT_MIN_SECONDS
            else:
                rate_limit_wait = min(rate_limit_wait * 2, RATE_LIMIT_MAX_SECONDS)
            wait = rate_limit_wait + random.randint(0, JITTER_SECONDS)
            log(f"Oracle says too many requests. Wait {wait}s, then try again.")
        else:
            wait = RETRY_SECONDS + random.randint(-JITTER_SECONDS, JITTER_SECONDS)
        time.sleep(wait)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\nstopped")
        sys.exit(130)
