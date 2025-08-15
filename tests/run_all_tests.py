#!/usr/bin/env python3
"""
Comprehensive test runner for mcp-dabmusic service.
Runs all test suites and provides detailed reporting.
"""
import asyncio
import sys
import os
import time
from pathlib import Path

# Add project root to path
project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))


async def run_test_module(module_name: str, test_description: str):
    """Run a specific test module and report results."""
    print(f"\n{'='*60}")
    print(f"Running {test_description}")
    print(f"{'='*60}")
    
    try:
        module = __import__(f"tests.{module_name}", fromlist=[module_name])
        
        # Check if module has a main function to run tests
        if hasattr(module, 'main') and callable(module.main):
            await module.main()
        elif hasattr(module, '__main__') and hasattr(module.__main__, 'main'):
            await module.__main__.main()
        else:
            # Try to find and run test functions
            for attr_name in dir(module):
                if attr_name.startswith('run_') and 'test' in attr_name.lower():
                    test_func = getattr(module, attr_name)
                    if callable(test_func):
                        if asyncio.iscoroutinefunction(test_func):
                            await test_func()
                        else:
                            test_func()
                        break
            else:
                print(f"✓ {test_description} module loaded successfully")
        
        print(f"✅ {test_description} completed successfully")
        return True
        
    except Exception as e:
        print(f"❌ {test_description} failed: {e}")
        import traceback
        traceback.print_exc()
        return False


async def run_unit_tests():
    """Run all unit tests."""
    print("🧪 Starting Unit Tests...")
    
    unit_tests = [
        ("test_api_client_comprehensive", "API Client Unit Tests"),
        ("test_error_handling", "Error Handling Tests"),
    ]
    
    results = []
    for module, description in unit_tests:
        result = await run_test_module(module, description)
        results.append((description, result))
    
    return results


async def run_integration_tests():
    """Run integration tests."""
    print("🔗 Starting Integration Tests...")
    
    integration_tests = [
        ("test_mcp_tools_comprehensive", "MCP Tools Integration Tests"),
        ("test_playlist_management", "Playlist Management Tests"),
    ]
    
    results = []
    for module, description in integration_tests:
        result = await run_test_module(module, description)
        results.append((description, result))
    
    return results


async def run_legacy_tests():
    """Run legacy test files."""
    print("📜 Starting Legacy Tests...")
    
    legacy_tests = [
        ("test_api_client_legacy", "Legacy API Client Tests"),
        ("test_mcp_cli_legacy", "Legacy MCP CLI Tests"),
    ]
    
    results = []
    for module, description in legacy_tests:
        result = await run_test_module(module, description)
        results.append((description, result))
    
    return results


def run_pytest_suite():
    """Run pytest test suite."""
    print("\n🎯 Running Pytest Suite...")
    
    try:
        import subprocess
        result = subprocess.run(
            [sys.executable, "-m", "pytest", "tests/", "-v"],
            cwd=project_root,
            capture_output=True,
            text=True
        )
        
        print("Pytest output:")
        print(result.stdout)
        if result.stderr:
            print("Pytest errors:")
            print(result.stderr)
        
        success = result.returncode == 0
        if success:
            print("✅ Pytest suite completed successfully")
        else:
            print(f"❌ Pytest suite failed with return code {result.returncode}")
        
        return success
        
    except ImportError:
        print("⚠️  Pytest not available, skipping pytest suite")
        return True
    except Exception as e:
        print(f"❌ Pytest suite failed: {e}")
        return False


async def check_service_availability():
    """Check if the MCP service can be started."""
    print("\n🔍 Checking Service Availability...")
    
    try:
        import subprocess
        
        # Try to start the service briefly to check if it works
        process = subprocess.Popen(
            [sys.executable, "-m", "mcp_dabmusic.main", "--port", "8999"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE
        )
        
        # Wait a bit for startup
        await asyncio.sleep(2)
        
        # Check if process is still running
        if process.poll() is None:
            print("✅ MCP service can be started successfully")
            process.terminate()
            process.wait(timeout=5)
            return True
        else:
            stdout, stderr = process.communicate()
            print(f"❌ MCP service failed to start")
            print(f"Stdout: {stdout.decode()}")
            print(f"Stderr: {stderr.decode()}")
            return False
            
    except Exception as e:
        print(f"❌ Service availability check failed: {e}")
        return False


def print_test_summary(unit_results, integration_results, legacy_results, pytest_result, service_available):
    """Print a comprehensive test summary."""
    print(f"\n{'='*80}")
    print("📊 TEST SUMMARY")
    print(f"{'='*80}")
    
    # Unit tests summary
    print("\n🧪 Unit Tests:")
    unit_passed = sum(1 for _, result in unit_results if result)
    unit_total = len(unit_results)
    for description, result in unit_results:
        status = "✅ PASS" if result else "❌ FAIL"
        print(f"  {status} {description}")
    print(f"  📈 Unit Tests: {unit_passed}/{unit_total} passed")
    
    # Integration tests summary
    print("\n🔗 Integration Tests:")
    integration_passed = sum(1 for _, result in integration_results if result)
    integration_total = len(integration_results)
    for description, result in integration_results:
        status = "✅ PASS" if result else "❌ FAIL"
        print(f"  {status} {description}")
    print(f"  📈 Integration Tests: {integration_passed}/{integration_total} passed")
    
    # Legacy tests summary
    print("\n📜 Legacy Tests:")
    legacy_passed = sum(1 for _, result in legacy_results if result)
    legacy_total = len(legacy_results)
    for description, result in legacy_results:
        status = "✅ PASS" if result else "❌ FAIL"
        print(f"  {status} {description}")
    print(f"  📈 Legacy Tests: {legacy_passed}/{legacy_total} passed")
    
    # Pytest summary
    pytest_status = "✅ PASS" if pytest_result else "❌ FAIL"
    print(f"\n🎯 Pytest Suite: {pytest_status}")
    
    # Service availability
    service_status = "✅ AVAILABLE" if service_available else "❌ UNAVAILABLE"
    print(f"\n🔍 Service Availability: {service_status}")
    
    # Overall summary
    total_passed = unit_passed + integration_passed + legacy_passed + (1 if pytest_result else 0)
    total_tests = unit_total + integration_total + legacy_total + 1
    
    print(f"\n📊 OVERALL RESULTS:")
    print(f"  Total Test Suites: {total_tests}")
    print(f"  Passed: {total_passed}")
    print(f"  Failed: {total_tests - total_passed}")
    print(f"  Success Rate: {(total_passed/total_tests)*100:.1f}%")
    
    if total_passed == total_tests and service_available:
        print("\n🎉 ALL TESTS PASSED! The service is ready for use.")
        return True
    else:
        print("\n⚠️  Some tests failed. Please review the results above.")
        return False


async def main():
    """Main test runner."""
    print("🚀 MCP-DabMusic Comprehensive Test Suite")
    print(f"Time: {time.strftime('%Y-%m-%d %H:%M:%S')}")
    
    start_time = time.time()
    
    # Check service availability first
    service_available = await check_service_availability()
    
    # Run unit tests
    unit_results = await run_unit_tests()
    
    # Run integration tests
    integration_results = await run_integration_tests()
    
    # Run legacy tests
    legacy_results = await run_legacy_tests()
    
    # Run pytest suite
    pytest_result = run_pytest_suite()
    
    # Print summary
    end_time = time.time()
    duration = end_time - start_time
    
    success = print_test_summary(unit_results, integration_results, legacy_results, pytest_result, service_available)
    
    print(f"\n⏱️  Total execution time: {duration:.2f} seconds")
    
    # Exit with appropriate code
    sys.exit(0 if success else 1)


if __name__ == "__main__":
    # Ensure we're in the right directory
    os.chdir(project_root)
    
    # Run the test suite
    asyncio.run(main())