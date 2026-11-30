// The child of child_test.cpp: each line read from stdin is written back as "out: LINE" on stdout and "err: LINE" on
// stderr; "exit N" ends it with code N, "hang" stops reading (it then waits until it is killed), "spin MS" keeps a
// core busy for MS milliseconds and "sleep MS" waits as long without using it (each then echoes its line), and the end
// of its stdin ends it with code 7, after "bye" on stderr with no line end.
#include <chrono>
#include <cstdio>
#include <iostream>
#include <string>
#include <thread>

int main()
{
    std::string line;
    while (std::getline(std::cin, line)) {
        if (line.rfind("exit ", 0) == 0) {
            return std::stoi(line.substr(5));
        }
        if (line == "hang") {
            for (;;) {
                std::this_thread::sleep_for(std::chrono::seconds(1));
            }
        }
        if (line.rfind("spin ", 0) == 0) {
            const auto end = std::chrono::steady_clock::now() + std::chrono::milliseconds(std::stoi(line.substr(5)));
            volatile unsigned long long work = 0;
            while (std::chrono::steady_clock::now() < end) {
                work = work + 1;
            }
        }
        if (line.rfind("sleep ", 0) == 0) {
            std::this_thread::sleep_for(std::chrono::milliseconds(std::stoi(line.substr(6))));
        }
        std::cout << "out: " << line << "\n" << std::flush;
        std::cerr << "err: " << line << "\n" << std::flush; // CRLF on Windows, where stderr is in text mode
    }
    std::cerr << "bye" << std::flush;
    return 7;
}
